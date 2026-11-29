from validate_typeof_case import wrong_case_literals

SCHEMA = """SCHEMA IFC4X4;
ENTITY IfcPresentationLayerWithStyle;
 WHERE
  ApplicableOnlyToItems : SIZEOF(QUERY(temp <* AssignedItems | (SIZEOF(TYPEOF(temp) * ['IFC4X4.IfcGeometricRepresentationItem','IFC4X4.IFCMAPPEDITEM']) >= 1))) = SIZEOF(AssignedItems);
  Membership : 'IFC4X4.IfcCurve' IN TYPEOF(Item);
  Upper : 'IFC4X4.IFCCURVE' IN TYPEOF(Item);
  -- 'IFC4X4.IfcRemark' IN TYPEOF(x) is a comment
  Text : Name <> 'IFC4X4.IfcNotATypeof';
END_ENTITY;
END_SCHEMA;
"""


def test_reports_mixed_case_type_names_compared_with_typeof():
    assert list(wrong_case_literals(SCHEMA)) == [
        (4, "'IFC4X4.IfcGeometricRepresentationItem'"),
        (5, "'IFC4X4.IfcCurve'"),
    ]


def test_uppercase_names_pass():
    assert list(wrong_case_literals(SCHEMA.replace("IfcGeometricRepresentationItem", "IFCGEOMETRICREPRESENTATIONITEM").replace("'IFC4X4.IfcCurve'", "'IFC4X4.IFCCURVE'"))) == []
