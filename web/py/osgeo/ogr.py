"""ogr mínimo: Geometry (sobre shapely), Feature, Layer, DataSource, drivers Memory e GPKG."""
import os
import sqlite3
import struct

import numpy as np
import shapely
from shapely import geometry as sg

wkbPoint, wkbLineString, wkbPolygon = 1, 2, 3
wkbMultiPoint, wkbMultiLineString, wkbMultiPolygon, wkbGeometryCollection = 4, 5, 6, 7
wkbLinearRing = 101
wkbPolygon25D, wkbMultiPolygon25D, wkbLineString25D = -2147483645, -2147483642, -2147483646
OFTInteger, OFTReal, OFTString = 0, 2, 4

_NOMES = {1: "Point", 2: "Line String", 3: "Polygon", 4: "Multi Point", 5: "Multi Line String",
          6: "Multi Polygon", 7: "Geometry Collection", 101: "Linear Ring"}


def GT_Flatten(t):
    t = int(t)
    if t < 0:
        t += 2 ** 31
    return t % 1000 if t < 100000 else t


def GeometryTypeToName(t):
    return _NOMES.get(GT_Flatten(t), "Unknown")


_POR_NOME = {"Point": 1, "LineString": 2, "LinearRing": 2, "Polygon": 3, "MultiPoint": 4,
             "MultiLineString": 5, "MultiPolygon": 6, "GeometryCollection": 7}


class Geometry(object):
    def __init__(self, gtype=None, _shp=None):
        self._pts = []
        self._parts = []
        self._shp = _shp
        if _shp is not None:
            self._gtype = _POR_NOME[_shp.geom_type]
            self._anel = False
        else:
            self._gtype = int(gtype)
            self._anel = (self._gtype == wkbLinearRing)

    # --- construção -------------------------------------------------------
    def AddPoint(self, x, y, z=None):
        self._pts.append((float(x), float(y)))
        self._shp = None

    AddPoint_2D = AddPoint

    def AddGeometry(self, g):
        self._parts.append(g.Clone())
        self._shp = None

    def _forma(self):
        if self._shp is not None:
            return self._shp
        t = self._gtype
        if t in (wkbLineString, wkbLinearRing):
            if len(self._pts) >= 2:
                if t == wkbLinearRing:
                    s = sg.LinearRing(self._pts) if len(self._pts) >= 4 else sg.LineString(self._pts)
                else:
                    s = sg.LineString(self._pts)
            else:
                s = sg.LineString()
        elif t == wkbPoint:
            s = sg.Point(self._pts[0]) if self._pts else sg.Point()
        elif t == wkbPolygon:
            an = [p._forma() for p in self._parts]
            s = sg.Polygon(an[0], an[1:]) if an and not an[0].is_empty else sg.Polygon()
        elif t == wkbMultiPolygon:
            ps = [p._forma() for p in self._parts]
            s = sg.MultiPolygon([p for p in ps if p.geom_type == "Polygon" and not p.is_empty])
        elif t == wkbMultiLineString:
            s = sg.MultiLineString([p._forma() for p in self._parts])
        else:
            s = sg.GeometryCollection([p._forma() for p in self._parts])
        self._shp = s
        return s

    @property
    def shp(self):
        return self._forma()

    @staticmethod
    def _wrap(s):
        return Geometry(_shp=s)

    # --- consulta ------------------------------------------------------------
    def GetGeometryType(self):
        if self._anel:
            return wkbLinearRing
        return self._gtype if self._shp is None else _POR_NOME[self._shp.geom_type]

    def GetPointCount(self):
        s = self._forma()
        if s.geom_type in ("LineString", "LinearRing"):
            return len(s.coords)
        if s.geom_type == "Point":
            return 0 if s.is_empty else 1
        return 0

    def GetX(self, i=0):
        return float(self._forma().coords[i][0])

    def GetY(self, i=0):
        return float(self._forma().coords[i][1])

    def GetGeometryCount(self):
        s = self._forma()
        if s.geom_type == "Polygon":
            return 0 if s.is_empty else 1 + len(s.interiors)
        if hasattr(s, "geoms"):
            return len(s.geoms)
        return 0

    def GetGeometryRef(self, i):
        s = self._forma()
        if s.geom_type == "Polygon":
            anel = s.exterior if i == 0 else s.interiors[i - 1]
            g = Geometry(_shp=sg.LineString(anel.coords))
            g._gtype = wkbLinearRing
            g._anel = True
            return g
        return Geometry._wrap(s.geoms[i])

    def Length(self):
        return float(self._forma().length)

    def GetArea(self):
        return float(self._forma().area)

    def IsEmpty(self):
        return bool(self._forma().is_empty)

    def IsValid(self):
        return bool(shapely.is_valid(self._forma()))

    def GetEnvelope(self):
        a, b, c, d = self._forma().bounds
        return (a, c, b, d)

    def ExportToWkt(self):
        return shapely.to_wkt(self._forma(), rounding_precision=-1, trim=True)

    def ExportToWkb(self):
        return shapely.to_wkb(self._forma(), byte_order=1)

    # --- operações -------------------------------------------------------------
    def Clone(self):
        g = Geometry(_shp=self._forma())
        g._anel = self._anel
        if self._anel:
            g._gtype = wkbLinearRing
        return g

    def FlattenTo2D(self):
        self._shp = shapely.force_2d(self._forma())
        self._gtype = _POR_NOME[self._shp.geom_type]

    def Intersection(self, o):
        return Geometry._wrap(self._forma().intersection(o._forma()))

    def Intersects(self, o):
        return bool(self._forma().intersects(o._forma()))

    def Union(self, o):
        return Geometry._wrap(self._forma().union(o._forma()))

    def UnionCascaded(self):
        s = self._forma()
        return Geometry._wrap(shapely.unary_union(s))

    def Buffer(self, d, quadsecs=30):
        return Geometry._wrap(self._forma().buffer(float(d), quad_segs=int(quadsecs)))

    def MakeValid(self):
        return Geometry._wrap(shapely.make_valid(self._forma()))


def CreateGeometryFromWkt(wkt):
    return Geometry._wrap(shapely.from_wkt(wkt))


# ---- campos, feições, camadas ---------------------------------------------------
class FieldDefn(object):
    def __init__(self, name, ftype):
        self.name, self.type = name, ftype


class FeatureDefn(object):
    def __init__(self, campos):
        self.campos = campos


class Feature(object):
    def __init__(self, defn):
        self._defn = defn
        self._v = {}
        self._geom = None
        self.fid = None

    def SetGeometry(self, g):
        self._geom = g.Clone()
        return 0

    SetGeometryDirectly = SetGeometry

    def GetGeometryRef(self):
        return self._geom

    def SetField(self, nome, valor):
        self._v[nome] = valor

    def GetField(self, nome):
        return self._v.get(nome)

    def GetFID(self):
        return self.fid


_SQL_TIPO = {OFTInteger: "INTEGER", OFTReal: "REAL", OFTString: "TEXT"}


class Layer(object):
    def __init__(self, nome, srs, gtype, gpkg=None):
        self.nome, self.srs, self.gtype = nome, srs, gtype
        self.campos = []
        self.feicoes = []
        self._i = 0
        self._gpkg = gpkg
        self._criada = False

    def CreateField(self, fd):
        self.campos.append(fd)
        return 0

    def GetLayerDefn(self):
        return FeatureDefn(self.campos)

    def _abrir_tabela(self):
        if self._criada or self._gpkg is None:
            return
        self._gpkg._criar_tabela(self)
        self._criada = True

    def CreateFeature(self, f):
        self._abrir_tabela()
        f.fid = len(self.feicoes) + 1
        if self._gpkg is not None:
            self._gpkg._inserir(self, f)
        else:
            self.feicoes.append(f)
            return 0
        self.feicoes.append(None)
        return 0

    def GetFeatureCount(self):
        return len(self.feicoes)

    def ResetReading(self):
        self._i = 0

    def GetNextFeature(self):
        if self._i >= len(self.feicoes):
            return None
        f = self.feicoes[self._i]
        self._i += 1
        return f

    def __iter__(self):
        for f in list(self.feicoes):
            yield f


class DataSource(object):
    def __init__(self, caminho=None, gpkg=False):
        self.caminho = caminho
        self.layers = []
        self._gpkg = gpkg
        self._con = None
        if gpkg:
            self._con = sqlite3.connect(caminho, isolation_level=None)
            c = self._con
            c.execute("PRAGMA application_id=1196444487")
            c.execute("PRAGMA user_version=10300")
            c.execute("CREATE TABLE gpkg_spatial_ref_sys(srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY, "
                      "organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL, "
                      "definition TEXT NOT NULL, description TEXT)")
            c.execute("INSERT INTO gpkg_spatial_ref_sys VALUES('Undefined cartesian SRS',-1,'NONE',-1,'undefined','')")
            c.execute("INSERT INTO gpkg_spatial_ref_sys VALUES('Undefined geographic SRS',0,'NONE',0,'undefined','')")
            c.execute("CREATE TABLE gpkg_contents(table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, "
                      "identifier TEXT UNIQUE, description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT "
                      "(strftime('%Y-%m-%dT%H:%M:%fZ','now')), min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, "
                      "srs_id INTEGER)")
            c.execute("CREATE TABLE gpkg_geometry_columns(table_name TEXT NOT NULL, column_name TEXT NOT NULL, "
                      "geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, "
                      "m TINYINT NOT NULL, PRIMARY KEY(table_name, column_name))")

    def CreateLayer(self, nome, srs=None, geom_type=wkbPolygon):
        lyr = Layer(nome, srs, geom_type, self if self._gpkg else None)
        self.layers.append(lyr)
        return lyr

    def GetLayer(self, i=0):
        return self.layers[i]

    # --- GeoPackage ---------------------------------------------------------------
    def _srs_id(self, srs):
        if srs is None or srs._crs is None:
            return 0
        crs = srs._crs
        cod = crs.to_epsg()
        org = "EPSG"
        if not cod:
            cod, org = 100000, "NONE"
        self._con.execute("INSERT OR IGNORE INTO gpkg_spatial_ref_sys VALUES(?,?,?,?,?,NULL)",
                          (crs.name, int(cod), org, int(cod), crs.to_wkt()))
        return int(cod)

    def _criar_tabela(self, lyr):
        c = self._con
        lyr._srs_id = self._srs_id(lyr.srs)
        cols = ", ".join('"%s" %s' % (f.name, _SQL_TIPO.get(f.type, "TEXT")) for f in lyr.campos)
        c.execute('CREATE TABLE "%s"(fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB%s)'
                  % (lyr.nome, (", " + cols) if cols else ""))
        tipo = {wkbPolygon: "POLYGON", wkbLineString: "LINESTRING", wkbPoint: "POINT",
                wkbMultiPolygon: "MULTIPOLYGON"}.get(GT_Flatten(lyr.gtype), "GEOMETRY")
        c.execute("INSERT INTO gpkg_contents(table_name,data_type,identifier,srs_id) VALUES(?,?,?,?)",
                  (lyr.nome, "features", lyr.nome, lyr._srs_id))
        c.execute("INSERT INTO gpkg_geometry_columns VALUES(?,?,?,?,0,0)", (lyr.nome, "geom", tipo, lyr._srs_id))

    def _inserir(self, lyr, f):
        g = f.GetGeometryRef()
        blob = None
        if g is not None:
            s = g.shp
            if s.is_empty:
                blob = b"GP\x00" + bytes([0b00010011]) + struct.pack("<i", lyr._srs_id) + shapely.to_wkb(s, byte_order=1)
            else:
                a, b, cc, d = s.bounds
                blob = (b"GP\x00" + bytes([0b00000011]) + struct.pack("<i", lyr._srs_id)
                        + struct.pack("<4d", a, cc, b, d) + shapely.to_wkb(s, byte_order=1))
        nomes = [fd.name for fd in lyr.campos]
        vals = []
        for n in nomes:
            v = f.GetField(n)
            if isinstance(v, (np.integer,)):
                v = int(v)
            elif isinstance(v, (np.floating,)):
                v = float(v)
            vals.append(v)
        ph = ",".join("?" * (len(nomes) + 1))
        cols = ",".join(['geom'] + ['"%s"' % n for n in nomes])
        self._con.execute('INSERT INTO "%s"(%s) VALUES(%s)' % (lyr.nome, cols, ph), [blob] + vals)

    def _fechar(self):
        if self._con is not None:
            try:
                for lyr in self.layers:
                    lyr._abrir_tabela()
            finally:
                self._con.close()
                self._con = None

    def __del__(self):
        try:
            self._fechar()
        except Exception:
            pass


class Driver(object):
    def __init__(self, nome):
        self.nome = nome

    def CreateDataSource(self, caminho):
        if self.nome == "GPKG":
            return DataSource(caminho, gpkg=True)
        return DataSource(caminho)


def GetDriverByName(nome):
    return Driver(nome)


def Open(caminho):
    raise NotImplementedError("ogr.Open não é usado no portal")


def UseExceptions():
    pass
