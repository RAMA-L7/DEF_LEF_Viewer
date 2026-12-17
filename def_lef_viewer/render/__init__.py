"""Batched Matplotlib floorplan renderer with LOD, spatial index, and incremental updates."""

from .plotter import (
    LayerVisibility,
    RenderedItem,
    RenderScene,
    SpatialGrid,
    apply_visibility,
    draw_scene,
    matches_query,
    update_highlights,
    update_lod,
)

__all__ = [
    "LayerVisibility",
    "RenderedItem",
    "RenderScene",
    "SpatialGrid",
    "apply_visibility",
    "draw_scene",
    "matches_query",
    "update_highlights",
    "update_lod",
]
