# Bolus Controller

Controleur du bolus repas de la boucle de gestion d'insuline.

## Description

Le Bolus Controller orchestre un bolus repas, a la demande. Il lit la glycemie depuis le CGM Service, calcule les doses d'insuline (bolus repas et correction), et envoie la commande d'injection au Pump Service. Il ne relit pas la glycemie apres l'injection, la boucle reste ouverte.

## Endpoints

| Endpoint | Methode | Description |
|----------|---------|-------------|
| `/meal-bolus` | POST | Calcule et injecte un bolus repas |
| `/health` | GET | Vérifie la santé du service |
| `/docs` | GET | Documentation Swagger |

## Configuration

Le service utilise Dynaconf pour la configuration. Les paramètres peuvent être surchargés via variables d'environnement préfixées par `BOLUS_`.

| Variable | Description | Defaut |
|----------|-------------|--------|
| `BOLUS_CGM_URL` | URL du CGM Service | settings.toml |
| `BOLUS_PUMP_URL` | URL du Pump Service | settings.toml |
| `BOLUS_MAX_DOSE` | Dose maximale autorisee (unites) | 10.0 |
| `BOLUS_RATE_LIMIT` | Limite de requetes | 20/minute |

## Developpement

### Installation

    git clone https://github.com/VOTRE_USERNAME/bolus-controller.git
    cd bolus-controller
    uv sync

### Lancer le service

    uv run uvicorn main:app --reload

### Tests

    # Tests unitaires et integration
    uv run pytest tests/test_unit.py tests/test_integration.py -v

    # Tests E2E (services deployes)
    BOLUS_SERVICE_URL=$(gcloud run services describe bolus-controller --region=europe-west1 --format='value(status.url)') uv run pytest tests/test_e2e.py -v

## Deploiement

    gcloud run deploy bolus-controller \
      --source . \
      --region europe-west1 \
      --allow-unauthenticated \
      --set-env-vars="BOLUS_CGM_URL=$(gcloud run services describe cgm-service --region=europe-west1 --format='value(status.url)'),BOLUS_PUMP_URL=$(gcloud run services describe pump-service --region=europe-west1 --format='value(status.url)')"

## Architecture

Le Bolus Controller orchestre le capteur et la pompe :

    ┌─────────────┐                      ┌─────────────────┐
    │ CGM Service │ <── GET /glucose ─── │ Bolus Controller│
    │ (Firestore) │                      └─────────────────┘
    └─────────────┘                                │
                                                   │
    ┌──────────────┐                               │
    │ Pump Service │ <── POST /inject ─────────────┘
    └──────────────┘

**Note** : Le CGM Service garde la dernière lecture dans Firestore (collection `cgm_cache`), partagée par toutes ses instances Cloud Run, qui restent ainsi sans état local. L'API `/glucose` reste identique et compatible avec le Bolus Controller.

## Formules medicales

- **Bolus repas (ICR)** : dose = glucides / CARB_RATIO (10 g par unite)
- **Correction (ISF)** : dose = (glycemie - cible) / ISF (50 mg/dL par unite)
- **Seuil correction** : 180 mg/dL
- **Cible glycemique** : 100 mg/dL

## Technologies

- **Framework** : FastAPI (Python 3.11)
- **Configuration** : Dynaconf
- **HTTP Client** : httpx, nouvelles tentatives avec tenacity
- **Rate Limiting** : slowapi
- **Deploiement** : Google Cloud Run (europe-west1)
- **Observabilite** : Cloud Logging

## Tests

| Type | Fichier | Nombre |
|------|---------|--------|
| Unitaires | test_unit.py | 14 |
| Integration | test_integration.py | 11 |
| E2E | test_e2e.py | 7 |
| **Total** | | **32** |

---
TP Architecture Technique Complexe - Web School Factory