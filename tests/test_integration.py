"""Tests d'integration pour les endpoints API."""

import pytest
import pytest_asyncio
import respx
from httpx import Response, AsyncClient, ASGITransport
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock
import httpx

from main import app, settings, cgm_client, pump_client


@pytest.fixture
def client():
    """Client de test FastAPI synchrone."""
    return TestClient(app)


@pytest_asyncio.fixture
async def async_client():
    """Client de test FastAPI asynchrone."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


class TestMealBolusEndpoint:
    """Tests d'integration pour l'endpoint /meal-bolus."""

    @respx.mock
    def test_meal_bolus_success(self, client):
        """Test: Bolus repas reussi."""
        respx.get(f"{settings.CGM_URL}/glucose").mock(
            return_value=Response(200, json={"value": 150.0})
        )
        respx.post(f"{settings.PUMP_URL}/inject").mock(
            return_value=Response(200, json={"status": "success", "dose": 6.0})
        )

        response = client.post("/meal-bolus", json={"carbs": 60.0})

        assert response.status_code == 200
        data = response.json()
        assert data["carbs"] == 60.0
        assert data["meal_dose"] == 6.0
        assert data["correction_dose"] == 0.0  # glycemie < seuil
        assert data["total_dose"] == 6.0

    @respx.mock
    def test_meal_bolus_with_correction(self, client):
        """Test: Bolus repas avec correction."""
        respx.get(f"{settings.CGM_URL}/glucose").mock(
            return_value=Response(200, json={"value": 230.0})
        )
        respx.post(f"{settings.PUMP_URL}/inject").mock(
            return_value=Response(200, json={"status": "success", "dose": 8.6})
        )

        response = client.post("/meal-bolus", json={"carbs": 60.0})

        assert response.status_code == 200
        data = response.json()
        assert data["meal_dose"] == 6.0
        assert data["correction_dose"] == pytest.approx(2.6, rel=0.01)

    @respx.mock
    def test_meal_bolus_exceeds_max_dose(self, client):
        """Test: Bolus refuse si > MAX_DOSE."""
        respx.get(f"{settings.CGM_URL}/glucose").mock(
            return_value=Response(200, json={"value": 300.0})
        )

        response = client.post("/meal-bolus", json={"carbs": 80.0})

        assert response.status_code == 400
        assert "MAX_DOSE" in response.json()["detail"]

    def test_meal_bolus_invalid_carbs_zero(self, client):
        """Test: Glucides a zero refuses."""
        response = client.post("/meal-bolus", json={"carbs": 0.0})

        assert response.status_code == 422

    def test_meal_bolus_invalid_carbs_negative(self, client):
        """Test: Glucides negatifs refuses."""
        response = client.post("/meal-bolus", json={"carbs": -10.0})

        assert response.status_code == 422

    def test_meal_bolus_invalid_carbs_too_high(self, client):
        """Test: Glucides > 200g refuses."""
        response = client.post("/meal-bolus", json={"carbs": 250.0})

        assert response.status_code == 422


class TestHealthEndpoint:
    """Tests d'integration pour l'endpoint /health."""

    @pytest.mark.asyncio
    @respx.mock
    async def test_health_check_healthy(self, async_client):
        """Test: Health check retourne healthy quand les services sont joignables."""
        respx.get(f"{settings.CGM_URL}/health").respond(
            status_code=200, json={"status": "healthy"}
        )
        respx.get(f"{settings.PUMP_URL}/health").respond(
            status_code=200, json={"status": "healthy"}
        )

        response = await async_client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["service"] == "Bolus Controller"
        assert "cgm_url" in data
        assert "pump_url" in data
        assert data["cgm_reachable"] is True
        assert data["pump_reachable"] is True

    @pytest.mark.asyncio
    async def test_health_check_degraded(self, async_client):
        """Test: Health check retourne degraded si un service est indisponible."""
        with (
            patch.object(
                cgm_client, "check_health", new_callable=AsyncMock, return_value=True
            ),
            patch.object(
                pump_client, "check_health", new_callable=AsyncMock, return_value=False
            ),
        ):
            response = await async_client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "degraded"
        assert data["cgm_reachable"] is True
        assert data["pump_reachable"] is False

    @pytest.mark.asyncio
    async def test_health_check_degraded_on_http_error(self, async_client):
        """Test: Health check retourne degraded sur erreur HTTP."""
        with (
            patch.object(
                cgm_client, "check_health", new_callable=AsyncMock, return_value=True
            ),
            patch.object(
                pump_client, "check_health", new_callable=AsyncMock, return_value=False
            ),
        ):
            response = await async_client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "degraded"
        assert data["cgm_reachable"] is True
        assert data["pump_reachable"] is False


class TestOpenAPI:
    """Tests de la documentation OpenAPI."""

    def test_openapi_available(self, client):
        """Test: Documentation OpenAPI disponible."""
        response = client.get("/openapi.json")

        assert response.status_code == 200
        data = response.json()
        assert "paths" in data
        assert "/meal-bolus" in data["paths"]
        assert "/health" in data["paths"]

    def test_openapi_docs_available(self, client):
        """Test: Documentation Swagger disponible."""
        response = client.get("/docs")

        assert response.status_code == 200