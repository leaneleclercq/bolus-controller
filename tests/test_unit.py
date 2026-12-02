"""Tests unitaires pour le Bolus Controller."""

import pytest

from main import (
    MealBolusRequest,
    ServiceError,
    calculate_meal_bolus,
    calculate_correction_dose,
    settings,
)


class TestMealBolusRequestModel:
    """Tests du modele Pydantic MealBolusRequest."""

    def test_valid_carbs(self):
        """Test : Quantite de glucides valide."""
        request = MealBolusRequest(carbs=60.0)
        assert request.carbs == 60.0

    def test_carbs_at_maximum(self):
        """Test : Glucides au maximum autorise (200g)."""
        request = MealBolusRequest(carbs=200.0)
        assert request.carbs == 200.0

    def test_carbs_above_maximum(self):
        """Test : Glucides au-dessus du maximum refuse."""
        with pytest.raises(ValueError):
            MealBolusRequest(carbs=201.0)

    def test_carbs_zero_or_negative(self):
        """Test : Glucides zero ou negatifs refuses."""
        with pytest.raises(ValueError):
            MealBolusRequest(carbs=0.0)
        with pytest.raises(ValueError):
            MealBolusRequest(carbs=-10.0)


class TestCalculateMealBolus:
    """Tests de la fonction calculate_meal_bolus."""

    def test_standard_meal(self):
        """Test : Repas standard 60g -> 6 unites."""
        assert calculate_meal_bolus(60.0) == 6.0

    def test_small_meal(self):
        """Test : Petit repas 30g -> 3 unites."""
        assert calculate_meal_bolus(30.0) == 3.0

    def test_at_max_dose(self):
        """Test : Repas 100g -> 10 unites (MAX_DOSE)."""
        assert calculate_meal_bolus(100.0) == settings.MAX_DOSE

    def test_above_max_dose_capped(self):
        """Test : Repas 150g -> plafonne a MAX_DOSE (10 unites)."""
        assert calculate_meal_bolus(150.0) == settings.MAX_DOSE


class TestCalculateCorrectionDose:
    """Tests de la fonction calculate_correction_dose."""

    def test_below_threshold_no_correction(self):
        """Test : Glycemie sous le seuil -> pas de correction."""
        assert calculate_correction_dose(150.0) == 0.0

    def test_just_below_threshold_no_correction(self):
        """Test : Glycemie juste sous le seuil (179) -> pas de correction."""
        assert calculate_correction_dose(179.0) == 0.0

    def test_above_threshold_correction(self):
        """Test : Glycemie 230 -> (230-100)/50 = 2.6 unites."""
        dose = calculate_correction_dose(230.0)
        assert dose == pytest.approx(2.6, rel=0.01)

    def test_high_glucose_capped(self):
        """Test : Glycemie tres elevee -> plafonne a MAX_DOSE."""
        dose = calculate_correction_dose(700.0)  # (700-100)/50 = 12 unites
        assert dose == settings.MAX_DOSE


class TestServiceError:
    """Tests de l'exception personnalisee ServiceError."""

    def test_error_with_message(self):
        """Test : Exception avec message."""
        error = ServiceError("CGM", "Service indisponible")
        assert error.service == "CGM"
        assert error.message == "Service indisponible"
        assert error.status_code is None

    def test_error_with_status_code(self):
        """Test : Exception avec code de statut."""
        error = ServiceError("Pump", "Erreur serveur", 503)
        assert error.status_code == 503