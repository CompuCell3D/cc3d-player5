# Player utilities and VTK Qt integration

`PlayerInteractionWidget.py` contains the Player's PyQt6/VTK interaction
adapter. It wraps VTK 9.7's installed `QVTKRenderWindowInteractor` and
reproduces the legacy CC3D mouse conventions for 2-D and 3-D views.

Current graphics code must import:

```python
from cc3d.player5.Utilities.PlayerInteractionWidget import PlayerInteractionWidget

widget = PlayerInteractionWidget(mode="2D")
```

The old local `QVTKRenderWindowInteractor*.py` implementations and the old
`QVTKRenderWidget.py` actor-picker implementation have been removed from
`Utilities`. The actor-picker example is kept under `scripts/` as
`actor_picker_demo.py` for reference.
