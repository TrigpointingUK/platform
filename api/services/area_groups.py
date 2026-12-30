"""Group areas by area type for API responses."""

from collections.abc import Iterable

from api.models.area import Area
from api.schemas.area import AreaGroupResponse, AreaResponse, AreaTypeResponse


def group_areas_by_type(areas: Iterable[Area]) -> list[AreaGroupResponse]:
    """
    Group areas by type, with the groups sorted by type name.

    Areas keep their given order within each group. Load area_type with the
    areas, otherwise each type costs a query.
    """
    groups: dict[int, AreaGroupResponse] = {}
    for area in areas:
        type_id = int(area.area_type.id)
        if type_id not in groups:
            groups[type_id] = AreaGroupResponse(
                area_type=AreaTypeResponse.model_validate(area.area_type), areas=[]
            )
        group = groups[type_id]
        group.areas.append(
            AreaResponse(
                id=int(area.id),
                name=str(area.name),
                code=str(area.code) if area.code else None,
                area_type=group.area_type,
            )
        )
    return sorted(groups.values(), key=lambda g: g.area_type.name)
