"""osr mínimo: SpatialReference sobre pyproj."""
from pyproj import CRS


class SpatialReference(object):
    def __init__(self, wkt=None):
        self._crs = None
        if wkt and str(wkt).strip():
            try:
                self._crs = CRS.from_wkt(wkt)
            except Exception:
                self._crs = None

    def ImportFromEPSG(self, code):
        self._crs = CRS.from_epsg(int(code))
        return 0

    def IsGeographic(self):
        return bool(self._crs is not None and self._crs.is_geographic)

    def IsProjected(self):
        return bool(self._crs is not None and self._crs.is_projected)

    def ExportToWkt(self):
        return self._crs.to_wkt() if self._crs is not None else ""

    def GetAuthorityCode(self, _key=None):
        try:
            c = self._crs.to_epsg() if self._crs is not None else None
            return str(c) if c else None
        except Exception:
            return None
