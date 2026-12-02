"""Tests End-to-End pour le Bolus Controller deploye.

Ces tests s'executent contre un service reel deploye sur Google Cloud Run.
Ils necessitent la variable d'environnement BOLUS_SERVICE_URL.

Usage:
    BOLUS_SERVICE_URL=$(gcloud run services describe bolus-controller --region=europe-west1 --format='value(status.url)') uv run pytest tests/test_e2e.py -v
"""

import os

import httpx
import pytest

# URL du service deploye (requise)
SERVICE_URL = os.getenv("BOLUS_SERVICE_URL")


@pytest.fixture
def service_url():
    """Retourne l'URL du service deploye."""
    if not SERVICE_URL:
        pytest.skip("BOLUS_SERVICE_URL non definie - tests E2E ignores")
    return SERVICE_URL


class TestMealBolusEndpointE2E:
    """Tests E2E pour l'endpoint /meal-bolus."""

    def test_meal_bolus_returns_valid_response(self, service_url):
        """Test: L'endpoint /meal-bolus retourne une reponse valide."""
        response = httpx.post(
            f"{service_url}/meal-bolus",
            json={"carbs": 60.0},
            timeout=10.0,
        )

        # Le service peut retourner 200 (succes), 400 (MAX_DOSE depasse)
        # ou 500 (CGM ou Pump indisponible, gestionnaire global d'exceptions)
        assert response.status_code in [200, 400, 500]

        if response.status_code == 200:
            data = response.json()
            assert "carbs" in data
            assert "meal_dose" in data
            assert "correction_dose" in data
            assert "total_dose" in data
            assert "glucose_before" in data
            assert "injection_result" in data

    def test_meal_bolus_validates_carbs(self, service_url):
        """Test: L'endpoint /meal-bolus valide les glucides."""
        response = httpx.post(
            f"{service_url}/meal-bolus",
            json={"carbs": 250.0},  # Trop eleve
            timeout=10.0,
        )

        assert response.status_code == 422

    def test_meal_bolus_response_time(self, service_url):
        """Test: L'endpoint /meal-bolus repond en moins de 10 secondes."""
        import time

        start = time.time()
        response = httpx.post(
            f"{service_url}/meal-bolus",
            json={"carbs": 60.0},
            timeout=15.0,
        )
        elapsed = time.time() - start

        assert response.status_code in [200, 400, 500]
        assert elapsed < 10.0, f"Temps de reponse trop long: {elapsed:.2f}s"


class TestHealthEndpointE2E:
    """Tests E2E pour l'endpoint /health."""

    def test_health_check_returns_valid_response(self, service_url):
        """Test: L'endpoint /health retourne une reponse valide."""
        response = httpx.get(f"{service_url}/health", timeout=10.0)

        assert response.status_code == 200
        data = response.json()

        assert data["status"] in ["healthy", "degraded"]
        assert data["service"] == "Bolus Controller"
        assert "version" in data
        assert "cgm_url" in data
        assert "pump_url" in data
        assert "cgm_reachable" in data
        assert "pump_reachable" in data

    def test_health_check_status_consistency(self, service_url):
        """Test: Le status est coherent avec cgm_reachable et pump_reachable."""
        response = httpx.get(f"{service_url}/health", timeout=10.0)

        assert response.status_code == 200
        data = response.json()

        if data["cgm_reachable"] and data["pump_reachable"]:
            assert data["status"] == "healthy"
        else:
            assert data["status"] == "degraded"


class TestOpenAPIE2E:
    """Tests E2E pour la documentation OpenAPI."""

    def test_openapi_docs_available(self, service_url):
        """Test: La documentation Swagger est accessible."""
        response = httpx.get(f"{service_url}/docs", timeout=10.0)
        assert response.status_code == 200

    def test_openapi_json_available(self, service_url):
        """Test: Le schema OpenAPI JSON est accessible."""
        response = httpx.get(f"{service_url}/openapi.json", timeout=10.0)
        assert response.status_code == 200
        data = response.json()
        assert "paths" in data
        assert "/meal-bolus" in data["paths"]
        assert "/health" in data["paths"]