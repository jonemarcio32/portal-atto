# -*- coding: utf-8 -*-
def classFactory(iface):
    from .plugin import PainelPlugin
    return PainelPlugin(iface)
