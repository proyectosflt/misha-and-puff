from datetime import datetime

import pytz

# Valor alto para que las prioridades vacías o en 0 queden al final
SORT_LAST = 999999


def local_date(dt, company):
    """Convierte un datetime UTC a fecha en la zona horaria de la compañía."""
    if not dt:
        return False
    tz = pytz.timezone(company.partner_id.tz or 'UTC')
    return pytz.utc.localize(dt).astimezone(tz).date()

def local_datetime(day, company):
    """Convierte una fecha local en datetime UTC (naive) para campos Datetime.

    Escribir una fecha simple en un Datetime la guarda a las 00:00 UTC, que en
    Lima es el día anterior a las 19:00. Se usa la hora local actual en ese día
    para que la fecha y la hora mostradas (por ejemplo en la guía) sean coherentes.
    """
    if not day:
        return False
    tz = pytz.timezone(company.partner_id.tz or 'UTC')
    hora_local = datetime.now(tz).time().replace(microsecond=0)
    local_dt = tz.localize(datetime.combine(day, hora_local))
    return local_dt.astimezone(pytz.utc).replace(tzinfo=None)
