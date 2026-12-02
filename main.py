"""Bolus Controller - Controleur du bolus repas, orchestre le capteur et la pompe."""

import logging
import sys
from contextlib import asynccontextmanager
from typing import Optional

import httpx
from dynaconf import Dynaconf
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

# ============================================================================
# CONFIGURATION (Dynaconf)
# ============================================================================

settings = Dynaconf(
    settings_files=["settings.toml"],
    envvar_prefix="BOLUS",  # Variables d'env: BOLUS_CGM_URL, BOLUS_PUMP_URL, etc.
)

# ============================================================================
# LOGGING
# ============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# ============================================================================
# HTTP CLIENT TIMEOUT
# ============================================================================

TIMEOUT = httpx.Timeout(settings.HTTP_TIMEOUT_TOTAL, connect=settings.HTTP_TIMEOUT_CONNECT)

# ============================================================================
# SCHEMAS PYDANTIC
# ============================================================================


class MealBolusRequest(BaseModel):
    """Requete de bolus repas."""

    carbs: float = Field(..., gt=0, le=200, description="Quantite de glucides en grammes")


class HealthStatus(BaseModel):
    """Statut de sante du service."""

    status: str
    service: str
    version: str
    cgm_url: str
    cgm_reachable: bool
    pump_url: str
    pump_reachable: bool


# ============================================================================
# EXCEPTIONS
# ============================================================================


class ServiceError(Exception):
    """Erreur lors de la communication avec un service externe."""

    def __init__(self, service: str, message: str, status_code: Optional[int] = None):
        self.service = service
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)

# ============================================================================
# CLIENT HTTP AVEC RETRY
# ============================================================================


class ServiceClient:
    """Client HTTP avec retry automatique."""

    def __init__(self, base_url: str, service_name: str):
        self.base_url = base_url
        self.service_name = service_name
        self.timeout = TIMEOUT

    @retry(
        stop=stop_after_attempt(settings.RETRY_ATTEMPTS),
        wait=wait_exponential(
            multiplier=settings.RETRY_MULTIPLIER,
            min=settings.RETRY_MIN_WAIT,
            max=settings.RETRY_MAX_WAIT,
        ),
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.NetworkError)),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    async def get(self, endpoint: str) -> dict:
        """GET avec retry automatique."""
        logger.info("Appel GET %s%s", self.base_url, endpoint)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self.base_url}{endpoint}")
            response.raise_for_status()
            result = response.json()
            logger.info("Reponse GET %s : %s", endpoint, result)
            return result

    @retry(
        stop=stop_after_attempt(settings.RETRY_ATTEMPTS),
        wait=wait_exponential(
            multiplier=settings.RETRY_MULTIPLIER,
            min=settings.RETRY_MIN_WAIT,
            max=settings.RETRY_MAX_WAIT,
        ),
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.NetworkError)),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    async def post(self, endpoint: str, json: dict) -> dict:
        """POST avec retry automatique."""
        logger.info("Appel POST %s%s avec payload: %s", self.base_url, endpoint, json)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(f"{self.base_url}{endpoint}", json=json)
            response.raise_for_status()
            result = response.json()
            logger.info("Reponse POST %s : %s", endpoint, result)
            return result

    async def check_health(self) -> bool:
        """Vérifie la disponibilité du service."""
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(settings.HEALTH_CHECK_TIMEOUT)
            ) as client:
                response = await client.get(f"{self.base_url}/health")
                return response.status_code == 200
        except Exception:
            return False


# ============================================================================
# CLIENTS POUR LES SERVICES EXTERNES
# ============================================================================

cgm_client = ServiceClient(settings.CGM_URL, "CGM Service")
pump_client = ServiceClient(settings.PUMP_URL, "Pump Service")


# ============================================================================
# ALGORITHMES DE CALCUL
# ============================================================================


def calculate_meal_bolus(carbs: float) -> float:
    """
    Calcule le bolus repas selon le ratio insuline/glucides (ICR).

    Ratio : 1 unite pour 10g de glucides
    Exemple : 60g -> 6 unites
    """
    dose = carbs / settings.CARB_RATIO
    return min(dose, settings.MAX_DOSE)


def calculate_correction_dose(glucose: float) -> float:
    """
    Calcule la dose de correction selon le facteur de sensibilite (ISF).

    Si glycemie < seuil (180 mg/dL) : pas de correction
    Sinon : (glycemie - cible) / ISF
    """
    if glucose < settings.HIGH_GLUCOSE_THRESHOLD_MG_DL:
        return 0.0

    dose = (glucose - settings.TARGET_GLUCOSE_MG_DL) / settings.INSULIN_SENSITIVITY_FACTOR_MG_DL_PER_U
    return min(dose, settings.MAX_DOSE)

# ============================================================================
# APPLICATION FASTAPI
# ============================================================================

limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gestionnaire de cycle de vie de l'application."""
    logger.info("Demarrage du Bolus Controller")
    logger.info("CGM URL: %s", settings.CGM_URL)
    logger.info("Pump URL: %s", settings.PUMP_URL)
    yield
    logger.info("Arret du Bolus Controller")


app = FastAPI(
    title=settings.SERVICE_NAME,
    version=settings.SERVICE_VERSION,
    lifespan=lifespan,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ============================================================================
# ENDPOINTS
# ============================================================================


@app.get("/health")
async def health_check() -> HealthStatus:
    """Vérifie la santé du service et de ses dépendances."""
    cgm_reachable = await cgm_client.check_health()
    pump_reachable = await pump_client.check_health()

    status = "healthy" if cgm_reachable and pump_reachable else "degraded"

    return HealthStatus(
        status=status,
        service=settings.SERVICE_NAME,
        version=settings.SERVICE_VERSION,
        cgm_url=settings.CGM_URL,
        cgm_reachable=cgm_reachable,
        pump_url=settings.PUMP_URL,
        pump_reachable=pump_reachable,
    )


@app.post("/meal-bolus")
@limiter.limit(settings.RATE_LIMIT)
async def request_meal_bolus(request: Request, meal_request: MealBolusRequest):
    """Orchestre le bolus repas : lit la glycemie, calcule la dose, injecte via Pump."""
    logger.info("Requete POST /meal-bolus recue - Carbs: %sg", meal_request.carbs)

    # 1. Lire glycemie depuis CGM Service
    logger.info("Etape 1 : Lecture de la glycemie via CGM Service")
    reading = await cgm_client.get("/glucose")
    glucose = reading.get("value")
    logger.info("Glycemie lue : %s mg/dL", glucose)

    # 2. Calculer bolus repas selon les glucides
    logger.info("Etape 2 : Calcul du bolus repas pour %sg de glucides", meal_request.carbs)
    meal_dose = calculate_meal_bolus(meal_request.carbs)
    logger.info("Bolus repas calcule : %s unites", meal_dose)

    # 3. Calculer correction si necessaire
    logger.info("Etape 3 : Calcul de la correction si necessaire")
    correction_dose = calculate_correction_dose(glucose)
    logger.info("Correction calculee : %s unites", correction_dose)

    # 4. Total = bolus repas + correction
    total_dose = meal_dose + correction_dose
    logger.info("Dose totale calculee : %s unites (repas: %s + correction: %s)",
                total_dose, meal_dose, correction_dose)

    # Verification MAX_DOSE (defense en profondeur)
    if total_dose > settings.MAX_DOSE:
        logger.warning(
            "Dose totale refusee : %s > MAX_DOSE (%s) - Repas: %s, Correction: %s",
            total_dose,
            settings.MAX_DOSE,
            meal_dose,
            correction_dose,
        )
        raise HTTPException(
            status_code=400,
            detail=(
                f"Bolus total refuse : {total_dose} unites > MAX_DOSE ({settings.MAX_DOSE}). "
                f"Decomposition : repas {meal_dose} UI + correction {correction_dose} UI."
            ),
        )

    # 5. Injection via Pump Service
    logger.info("Etape 4 : Injection via Pump Service")
    result = await pump_client.post("/inject", json={"dose": total_dose})

    logger.info("Bolus repas complete : %s unites injectees", total_dose)
    return {
        "carbs": meal_request.carbs,
        "glucose_before": glucose,
        "meal_dose": meal_dose,
        "correction_dose": correction_dose,
        "total_dose": total_dose,
        "injection_result": result,
    }

# ============================================================================
# EXCEPTION HANDLERS
# ============================================================================


@app.exception_handler(Exception)
async def global_exception_handler(
    _request: Request,
    exc: Exception,
) -> JSONResponse:
    """Gestionnaire global d'exceptions non gerees."""
    logger.exception("Erreur non geree: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Erreur interne du service"},
    )