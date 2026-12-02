from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from . import schemas as s, models as m, weather
from .db import get_db
from .security import require_permission, current_identity

router = APIRouter()


@router.get("/api/fire/admin/v1/session", response_model=s.Envelope[s.IdentityView])
def session(identity=Depends(current_identity)):
    return {"data": {"subjectId": identity.subject, "organization": identity.organization,
            "permissions": sorted(identity.permissions), "permissionsVersion": identity.permissions_version, "csrfToken": identity.csrf}}


@router.get("/api/fire/admin/v1/integrations", response_model=s.Envelope[s.IntegrationView])
def integrations(request: Request, identity=Depends(current_identity), db=Depends(get_db)):
    return {"data": request.app.state.providers.status(db, identity.organization)}


@router.get("/api/fire/admin/v1/weather-alerts", response_model=s.Envelope[s.AlertPage])
def alerts(request: Request, identity=Depends(require_permission("fire.weather.review")), db=Depends(get_db)):
    items = db.scalars(select(m.WeatherAlert).where(m.WeatherAlert.organization == identity.organization).order_by(m.WeatherAlert.observed_at.desc()).limit(200))
    status = request.app.state.providers.status(db, identity.organization)
    return {"data": {"items": [weather.alert_view(item) for item in items], "externalWeather": status["externalWeather"], "shuguanNotifications": status["shuguanNotifications"]}}


@router.post("/api/fire/admin/v1/weather-alerts/{alert_id}/decisions", response_model=s.Envelope[s.DecisionView])
def alert_decision(alert_id: str, data: s.DecisionInput, request: Request, identity=Depends(require_permission("fire.weather.review")), db=Depends(get_db)):
    result = weather.decide(db, request.app.state.providers, identity, alert_id, data)
    db.commit()
    return {"data": result}
