"""Assistant A3 · Agent de Recherche des Canaux & Cabinets (P1, AI-10 #30).

Implémente la Fiche A3 de `architecture-agentique.md` :
- Ne reçoit que l'offre **anonymisée** (aucune donnée personnelle ni CV ne sort de Doxa).
- Boucle bornée à **12 appels max** (`MAX_A3_CALLS = 12`) couvrant les 4 axes (`marche`,
  `secteur`, `localisation`, `canaux`) + `suggest_cabinets`.
- Scoring pondéré des canaux en **code déterministe** (`score_channels`) et vérification
  que chaque constat cité existe dans l'état.
- Émet **`channel_strategy_card`** (`ChannelStrategyCardBlock`) + `open_panel`
  `strategie_diffusion` sans jamais publier automatiquement.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol, TypedDict
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from recrutement_api.modules.assistant.context import (
    ROLE_CAPABILITIES_HINT,
    AgentUserContext,
    extract_user_context,
)
from recrutement_api.modules.assistant.logging_service import record_run_step
from recrutement_api.modules.assistant.schemas import (
    AssistantStatus,
    ChannelRecommendation,
    ChannelStrategyCardBlock,
    ChannelStrategyCardProps,
    OpenPanelDirective,
    StatusAlertCardBlock,
    StatusAlertCardProps,
    StrategySource,
)

A3_ALLOWED_ROLES: frozenset[str] = frozenset({"recruteur", "drh", "admin"})
MAX_A3_CALLS = 12
REQUIRED_AXES: tuple[Literal["marche", "secteur", "localisation", "canaux"], ...] = (
    "marche",
    "secteur",
    "localisation",
    "canaux",
)


class OffreAnonyme(BaseModel):
    """Offre strictement anonymisée (aucun nom, aucun CV)."""

    model_config = ConfigDict(extra="forbid")

    offre_id: int = Field(gt=0)
    intitule: str = Field(min_length=1, max_length=200)
    secteur: str = Field(min_length=1, max_length=100)
    seniorite: str = Field(default="Confirmé", max_length=64)
    wilaya: str = Field(default="Alger", max_length=80)
    urgence: Literal["NORMALE", "HAUTE"] = "NORMALE"
    profil_rare: bool = False


class ChannelHistoryStat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_code: Literal[
        "DIFFUSION_INTERNE",
        "PLATEFORME_EMPLOI",
        "RESEAUX_PROFESSIONNELS",
        "CABINET_SPECIALISE",
    ]
    label: str
    taux_conversion: float = Field(ge=0.0, le=1.0)
    delai_moyen_jours: int = Field(ge=1)


class ChannelsResearchPort(Protocol):
    def get_anonymized_offer(self, offre_id: int) -> OffreAnonyme: ...

    def get_channel_history(self, offre_id: int) -> tuple[int, list[ChannelHistoryStat]]:
        """Retourne `(internal_matches_count, stats_by_channel)`."""
        ...

    def search_axis(
        self,
        axis: Literal["marche", "secteur", "localisation", "canaux"],
        offre: OffreAnonyme,
    ) -> list[StrategySource]: ...

    def suggest_cabinets(self, specialite: str, wilaya: str) -> list[str]: ...


class A3ChannelsResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AssistantStatus
    run_id: str
    offre_id: int
    appels: int = 0
    missing_axes: list[str] = Field(default_factory=list)
    use_cabinet: bool = False
    suggested_cabinets: list[str] = Field(default_factory=list)
    message: str
    open_panel: OpenPanelDirective | None = None
    ui_blocks: list[dict[str, Any]] = Field(default_factory=list)


class EtatCanaux(TypedDict, total=False):
    offre_id: int
    offre: dict[str, Any]
    internal_matches: int
    history: list[dict[str, Any]]
    constats: list[dict[str, Any]]
    couverture: dict[str, int]
    cabinets: list[str]
    appels: int
    hors_perimetre: bool
    status: AssistantStatus
    reply_message: str
    open_panel: dict[str, Any] | None
    ui_blocks: list[dict[str, Any]]


def score_channels(
    *,
    offre: OffreAnonyme,
    internal_matches: int,
    history: list[ChannelHistoryStat],
    constats: list[StrategySource],
) -> tuple[list[ChannelRecommendation], bool, str | None]:
    """Calcule le score déterministe de chaque canal (même entrée -> même score)."""
    stats_map = {h.channel_code: h for h in history}
    raw_scores: dict[
        Literal[
            "DIFFUSION_INTERNE",
            "PLATEFORME_EMPLOI",
            "RESEAUX_PROFESSIONNELS",
            "CABINET_SPECIALISE",
        ],
        tuple[str, float, str],
    ] = {
        "DIFFUSION_INTERNE": (
            "Mobilité & Diffusion Interne Doxa",
            min(95.0, 45.0 + internal_matches * 12.0),
            "Publier en priorité en interne pendant 5 jours ouvrés.",
        ),
        "PLATEFORME_EMPLOI": (
            "Plateformes d'emploi Algérie (Emploitic / Ouedkniss Pro)",
            min(
                95.0,
                55.0
                + (
                    stats_map["PLATEFORME_EMPLOI"].taux_conversion * 40.0
                    if "PLATEFORME_EMPLOI" in stats_map
                    else 15.0
                ),
            ),
            "Publier le mardi matin avec mots-clés métier et wilaya explicite.",
        ),
        "RESEAUX_PROFESSIONNELS": (
            "Réseaux professionnels (LinkedIn)",
            min(95.0, 62.0 + (18.0 if offre.profil_rare else 8.0)),
            "Diffuser un post structuré + approche directe des profils du secteur.",
        ),
        "CABINET_SPECIALISE": (
            "Cabinet de recrutement spécialisé",
            min(
                95.0,
                35.0
                + (35.0 if offre.profil_rare else 0.0)
                + (20.0 if offre.urgence == "HAUTE" else 0.0),
            ),
            "Activer un cabinet spécialisé avec brief anonymisé validé par la DRH.",
        ),
    }

    ranked = sorted(raw_scores.items(), key=lambda kv: kv[1][1], reverse=True)
    recs: list[ChannelRecommendation] = []
    for idx, (code, (label, score, guidance)) in enumerate(ranked, start=1):
        recs.append(
            ChannelRecommendation(
                channel_code=code,
                label=label,
                priority=idx,
                score=round(score, 1),
                guidance=guidance,
                sources=constats[:4],
            )
        )

    use_cabinet = offre.profil_rare or offre.urgence == "HAUTE"
    justification = (
        f"Profil rare / urgence {offre.urgence} sur {offre.wilaya} : recours cabinet recommandé."
        if use_cabinet
        else None
    )
    return recs, use_cabinet, justification


def build_a3_channels_agent(*, research_port: ChannelsResearchPort) -> Any:
    """Compile l'agent borné A3 (max 12 appels, offre anonymisée, `channel_strategy_card`)."""

    def node_t1_t2_internal(state: EtatCanaux, config: RunnableConfig) -> EtatCanaux:
        ctx = extract_user_context(config)
        if ctx.role not in A3_ALLOWED_ROLES:
            hint = ROLE_CAPABILITIES_HINT[ctx.role]
            reason = f"L'agent A3 est réservé au Recruteur / DRH (rôle : '{ctx.role}'). {hint}"
            alert = StatusAlertCardBlock(
                props=StatusAlertCardProps(
                    code="FORBIDDEN", severity="error", title="Accès refusé à A3", reason=reason
                )
            )
            return {
                "hors_perimetre": True,
                "status": "FORBIDDEN",
                "reply_message": reason,
                "ui_blocks": [alert.model_dump(mode="json")],
            }
        offre = research_port.get_anonymized_offer(state["offre_id"])
        internal_matches, history = research_port.get_channel_history(state["offre_id"])
        return {
            "hors_perimetre": False,
            "offre": offre.model_dump(mode="json"),
            "internal_matches": internal_matches,
            "history": [h.model_dump(mode="json") for h in history],
            "constats": [],
            "couverture": dict.fromkeys(REQUIRED_AXES, 0),
            "cabinets": [],
            "appels": 0,
        }

    def route_after_t1(state: EtatCanaux) -> Literal["loop", "end_forbidden"]:
        return "end_forbidden" if state.get("hors_perimetre") else "loop"

    def node_research_step(state: EtatCanaux, config: RunnableConfig) -> EtatCanaux:
        offre = OffreAnonyme.model_validate(state["offre"])
        couverture = dict(state.get("couverture", {}))
        constats = list(state.get("constats", []))
        appels = int(state.get("appels", 0))
        cabinets = list(state.get("cabinets", []))

        next_axis = next((ax for ax in REQUIRED_AXES if couverture.get(ax, 0) < 1), None)
        if next_axis is not None and appels < MAX_A3_CALLS:
            found = research_port.search_axis(next_axis, offre)
            for item in found:
                constats.append(item.model_dump(mode="json"))
            couverture[next_axis] = couverture.get(next_axis, 0) + len(found)
            appels += 1
        elif (
            (offre.profil_rare or offre.urgence == "HAUTE")
            and not cabinets
            and appels < MAX_A3_CALLS
        ):
            cabinets = research_port.suggest_cabinets(offre.secteur, offre.wilaya)
            appels += 1

        return {
            "constats": constats,
            "couverture": couverture,
            "cabinets": cabinets,
            "appels": appels,
        }

    def route_research(state: EtatCanaux) -> Literal["loop", "score"]:
        appels = int(state.get("appels", 0))
        if appels >= MAX_A3_CALLS:
            return "score"
        couverture = state.get("couverture", {})
        if any(couverture.get(ax, 0) < 1 for ax in REQUIRED_AXES):
            return "loop"
        offre = OffreAnonyme.model_validate(state["offre"])
        if (offre.profil_rare or offre.urgence == "HAUTE") and not state.get("cabinets"):
            return "loop"
        return "score"

    def node_score_and_emit(state: EtatCanaux, config: RunnableConfig) -> EtatCanaux:
        offre = OffreAnonyme.model_validate(state["offre"])
        history = [ChannelHistoryStat.model_validate(h) for h in state.get("history", [])]
        constats = [StrategySource.model_validate(c) for c in state.get("constats", [])]
        couverture = state.get("couverture", {})
        missing_axes = [ax for ax in REQUIRED_AXES if couverture.get(ax, 0) < 1]

        recs, use_cabinet, cab_justif = score_channels(
            offre=offre,
            internal_matches=int(state.get("internal_matches", 0)),
            history=history,
            constats=constats,
        )
        open_panel = OpenPanelDirective(
            panel_id="strategie_diffusion",
            params={"offre_id": offre.offre_id},
            title=f"Stratégie de diffusion — Offre #{offre.offre_id}",
        )
        card = ChannelStrategyCardBlock(
            props=ChannelStrategyCardProps(
                offre_id=offre.offre_id,
                recommended_channels=recs,
                use_cabinet=use_cabinet,
                cabinet_justification=cab_justif,
                suggested_cabinets=list(state.get("cabinets", [])),
                missing_axes=missing_axes,
                open_panel=open_panel,
            )
        )
        return {
            "status": "OK",
            "reply_message": (
                f"Stratégie de diffusion sourcée prête pour l'offre #{offre.offre_id} "
                f"({len(recs)} canaux scorés, {len(constats)} constats vérifiés)."
            ),
            "open_panel": open_panel.model_dump(mode="json"),
            "ui_blocks": [card.model_dump(mode="json")],
        }

    graph = StateGraph(EtatCanaux)
    graph.add_node("t1", node_t1_t2_internal)
    graph.add_node("loop", node_research_step)
    graph.add_node("score", node_score_and_emit)
    graph.add_edge(START, "t1")
    graph.add_conditional_edges("t1", route_after_t1, {"loop": "loop", "end_forbidden": END})
    graph.add_conditional_edges("loop", route_research, {"loop": "loop", "score": "score"})
    graph.add_edge("score", END)
    return graph.compile()


def run_a3_channels_agent(
    *,
    context: AgentUserContext,
    offre_id: int,
    research_port: ChannelsResearchPort,
    session: Session | None = None,
    run_id: str | None = None,
) -> A3ChannelsResult:
    active_run_id = run_id or uuid4().hex
    compiled = build_a3_channels_agent(research_port=research_port)
    final_state: EtatCanaux = compiled.invoke(
        {"offre_id": offre_id},
        config={
            "configurable": context.to_langgraph_configurable(uuid4().hex),
            "recursion_limit": 25,
        },
    )
    if session is not None:
        record_run_step(
            session,
            run_id=active_run_id,
            conversation_id=None,
            user_id=context.user_id,
            assistant="A3",
            node="a3_channels_agent",
            input_summary={"offre_id": offre_id},
            output_summary={"appels": int(final_state.get("appels", 0))},
            status=final_state.get("status", "OK"),
        )
    raw_panel = final_state.get("open_panel")
    blocks = list(final_state.get("ui_blocks", []))
    use_cab = False
    missing_axes: list[str] = []
    if blocks and blocks[0].get("type") == "channel_strategy_card":
        props = blocks[0].get("props", {})
        use_cab = bool(props.get("use_cabinet", False))
        missing_axes = list(props.get("missing_axes", []))
    return A3ChannelsResult(
        status=final_state.get("status", "OK"),
        run_id=active_run_id,
        offre_id=offre_id,
        appels=int(final_state.get("appels", 0)),
        missing_axes=missing_axes,
        use_cabinet=use_cab,
        suggested_cabinets=list(final_state.get("cabinets", [])),
        message=final_state.get("reply_message", ""),
        open_panel=OpenPanelDirective.model_validate(raw_panel) if raw_panel else None,
        ui_blocks=blocks,
    )


__all__ = [
    "A3_ALLOWED_ROLES",
    "MAX_A3_CALLS",
    "REQUIRED_AXES",
    "A3ChannelsResult",
    "ChannelHistoryStat",
    "ChannelsResearchPort",
    "EtatCanaux",
    "OffreAnonyme",
    "build_a3_channels_agent",
    "run_a3_channels_agent",
    "score_channels",
]
