"""POST /simulate — Monte Carlo, Bayesian, or MCMC inference endpoint."""
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from models.schemas import PatientProfile, SimulationResult
from services.monte_carlo import simulate

logger = logging.getLogger(__name__)
router = APIRouter()


def _shape_result(result: SimulationResult, include: str | None) -> SimulationResult:
    """F-23 payload diet: slim per-center trends unless ?include=trends.

    The full trends object per center (4 metric-trend objects, 15-point
    sparkline arrays, and a national series duplicated identically across
    all centers) was 446,945 of the 570,725 bytes of a default kidney
    response. The frontend never renders any of it from this response —
    it reads only `trends.overall_direction` (export-handler.js), and the
    full series remain available from GET /trends/{city}/{organ}. So by
    default each center's trends are reduced to that one summary field;
    ?include=trends restores the full payload for export/research use.
    """
    expansions = {part.strip() for part in (include or "").split(",") if part.strip()}
    if "trends" in expansions:
        return result
    for city in result.cities:
        if city.trends:
            direction = city.trends.get("overall_direction")
            city.trends = {"overall_direction": direction} if direction is not None else None
    return result


@router.post("/simulate", response_model=SimulationResult)
def run_simulation(
    patient: PatientProfile,
    iterations: int = Query(default=None, ge=100, le=10000, description="Override default iteration count"),
    inference_mode: Literal["monte_carlo", "bayesian", "mcmc"] = Query(
        default="monte_carlo",
        description="Inference engine: 'monte_carlo' (default), 'bayesian' (exact), or 'mcmc' (posterior sampling)",
    ),
    copula_theta: float = Query(default=None, ge=0.1, le=5.0, description="Override Clayton copula theta (use_copula must be true)"),
    elasticity: float = Query(default=None, ge=0.1, le=1.0, description="Override supply-wait elasticity (default 0.65)"),
    bbn_granularity: str = Query(default="state", description="BBN region granularity: 'state' (~50) or 'full' (248 centers)"),
    seed: int = Query(default=None, ge=0, le=2147483647, description="RNG seed for reproducibility"),
    model_acceptance: bool = Query(default=False, description="Model center-level organ acceptance rates"),
    model_score_drift: bool = Query(default=False, description="Model MELD/LAS score progression during wait"),
    trend_years: float = Query(default=0.0, ge=0.0, le=5.0, description="Project trends forward N years (0=disabled)"),
    include: str = Query(default=None, description="Comma-separated response expansions. 'trends' restores the full per-center trend series; by default trends are slimmed to their overall_direction summary (F-23)"),
) -> SimulationResult:
    try:
        from tier_config import get_tier
        tier = get_tier()
        if iterations is not None and iterations > tier.max_iterations:
            iterations = tier.max_iterations
        if inference_mode not in tier.allowed_inference_modes:
            raise HTTPException(400, f"Inference mode '{inference_mode}' not available in {tier.name} tier")
        if bbn_granularity not in tier.allowed_bbn_granularity:
            # Coerce unknown/legacy values (e.g. the retired "classic") the
            # same way the schema validator does: to "state", never silently
            # up to the costlier "full" (2026-08 review).
            bbn_granularity = ("state" if "state" in tier.allowed_bbn_granularity
                               else tier.allowed_bbn_granularity[0])
        if tier.copula_theta_locked:
            copula_theta = None
        if tier.elasticity_locked:
            elasticity = None
        if trend_years > tier.max_trend_years:
            trend_years = tier.max_trend_years
        if inference_mode == "bayesian":
            try:
                from services.bayesian_network import simulate_bbn
            except ImportError as exc:
                # The engine is bbn_lite (numpy), NOT pgmpy — naming pgmpy here
                # sent operators after a 2GB dependency the project removed
                # on purpose (#258). Report what actually failed.
                logger.exception("bayesian engine import failed")
                raise HTTPException(
                    status_code=503,
                    detail=f"Bayesian inference unavailable: {exc}",
                ) from exc
            patient.bbn_granularity = bbn_granularity
            return _shape_result(simulate_bbn(patient), include)
        if inference_mode == "mcmc":
            try:
                from services.mcmc_inference import is_available, simulate_mcmc
            except ImportError:
                raise HTTPException(
                    status_code=503,
                    detail="MCMC inference unavailable (missing pymc/arviz dependencies)",
                )
            patient.bbn_granularity = bbn_granularity
            if not is_available(patient.organ, bbn_granularity):
                raise HTTPException(
                    status_code=503,
                    detail=f"MCMC trace not available for {patient.organ}. "
                           f"Run scripts/fit-mcmc-model.py --organ {patient.organ} to generate it.",
                )
            return _shape_result(simulate_mcmc(patient, n_iterations=iterations, seed=seed), include)
        return _shape_result(simulate(
            patient, n_iterations=iterations,
            copula_theta_override=copula_theta, elasticity_override=elasticity,
            seed=seed, model_acceptance=model_acceptance,
            model_score_drift=model_score_drift, trend_years=trend_years,
        ), include)
    except HTTPException:
        raise
    except ValueError as e:
        # e.g. an empty/unknown center_codes shortlist (#304)
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.exception("Simulation failed for %s/%s", patient.organ, inference_mode)
        raise HTTPException(status_code=500, detail="Simulation failed — see server logs") from e
