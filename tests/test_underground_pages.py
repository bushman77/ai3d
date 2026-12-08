import unittest
from tools.unreal.underground_pages import field_context,select

class UndergroundPagesTests(unittest.TestCase):
    def test_context(self):
        t=lambda name,data:dict(name=name,property_type="fixture",data=data)
        struct=lambda fields:dict(status="struct_fields",fields=fields,count=len(fields))
        array=lambda items:dict(status="array",items=items,count=len(items))
        ref=dict(status="reference",path="/Game/Cave")
        sub=struct([t("Level",ref),t("Condition",dict(status="opaque",runtime_type="Bool"))])
        root=struct([t("Versions",array([struct([t("SubLevels",array([sub]))])]))])
        d=dict(properties=[t("m_Data",root)])
        ctx=field_context(d,"m_Data[0].Versions[0][0].SubLevels[0][0].Level[0]")
        self.assertEqual(ctx["value"],ref)
        self.assertEqual(ctx["context"][-1]["siblings"][1]["name"],"Condition")
        with self.assertRaises(ValueError):field_context(d,"m_Data[0].Wrong[0]")
    def test_filter(self):
        def r(name):return dict(package=name,actor="a",group="unclassified_underground",counts=dict(overlapping_placements=1))
        d=dict(schema="ai3d.underground-opening-audit.v1",records=[r("Cave_01.umap"),r("Cave_Closed.umap"),r("Cave_Foliage.umap")])
        self.assertEqual([r["package"] for r in select(d)],["Cave_01.umap"])
