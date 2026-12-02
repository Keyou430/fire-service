from fastapi import APIRouter, Depends, Request
from . import schemas as s, models as m
from . import weather_settings
from .db import get_db
from .security import require_permission
from .weather_monitor import monitor_view, save_location

router = APIRouter(prefix="/api/fire/admin/v1")


@router.get("/weather-monitor", response_model=s.Envelope[s.WeatherMonitorView])
def monitor(request: Request, identity=Depends(require_permission("fire.weather.review")), db=Depends(get_db)):
    return {"data": monitor_view(db, identity, request.app.state.settings, request.app.state.providers)}


@router.put("/weather-location", response_model=s.Envelope[s.WeatherLocationView])
def configure_location(data: s.WeatherLocationInput, identity=Depends(require_permission("fire.weather.configure")), db=Depends(get_db)):
    result = save_location(db, identity, data)
    db.commit()
    return {"data": result}


@router.get("/weather-settings", response_model=s.Envelope[s.WeatherSettingsView])
def read_settings(identity=Depends(require_permission("fire.weather.configure")), db=Depends(get_db)):
    return {"data": weather_settings.settings_view(db.get(m.WeatherSettings, identity.organization))}


@router.put("/weather-settings", response_model=s.Envelope[s.WeatherSettingsView])
def update_settings(data: s.WeatherSettingsInput, request: Request,
        identity=Depends(require_permission("fire.weather.configure")), db=Depends(get_db)):
    result = weather_settings.save_settings(db, request.app.state.settings, request.app.state.providers, identity, data)
    db.commit()
    return {"data": result}


@router.get("/weather-credentials", response_model=s.Envelope[s.WeatherCredentialsView])
def read_credentials(request: Request, identity=Depends(require_permission("fire.weather.credentials.manage")), db=Depends(get_db)):
    return {"data": weather_settings.credentials_view(db.get(m.WeatherCredentials, identity.organization), request.app.state.settings)}


@router.put("/weather-credentials", response_model=s.Envelope[s.WeatherCredentialsView])
def update_credentials(data: s.WeatherCredentialsInput, request: Request,
        identity=Depends(require_permission("fire.weather.credentials.manage")), db=Depends(get_db)):
    return {"data": weather_settings.save_credentials(db, request.app.state.settings, identity, data)}
