"""PyQt6/VTK mouse interaction adapter used by the CC3D Player.

The installed VTK ``QVTKRenderWindowInteractor`` handles Qt6/OpenGL setup,
but it does not provide the legacy CC3D distinction between 2-D and 3-D mouse
schemes.  This adapter restores that behavior:

* 2-D left-drag forces Shift so trackball-camera interaction becomes pan;
  middle-drag also pans and right-drag zooms.
* 3-D left-drag rotates, right-drag pans, and middle-drag zooms.

The adapter deliberately uses ``vtkInteractorStyleTrackballCamera`` directly,
not ``vtkInteractorStyleSwitch``.  This keeps joystick mode out of the Player.
"""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QWidget

from cc3d.player5.Graphics.vtk_qt_setup import configure_vtk_qt

configure_vtk_qt()

from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera
from vtkmodules.vtkRenderingCore import vtkRenderer


class PlayerInteractionWidget(QVTKRenderWindowInteractor):
    """QVTK widget with the CC3D Player's 2-D and 3-D mouse conventions."""

    def __init__(self, mode: str = "3D", parent: QWidget | None = None) -> None:
        if mode not in {"2D", "3D"}:
            raise ValueError(f"Unsupported interaction mode: {mode}")

        self.mode = mode
        self.renderer = vtkRenderer()
        super().__init__(parent)

    def setMouseInteractionSchemeTo2D(self) -> None:
        """Use constrained 2-D pan/zoom interaction."""

        self.mode = "2D"

    def setMouseInteractionSchemeTo3D(self) -> None:
        """Use 3-D rotate/pan/zoom interaction."""

        self.mode = "3D"

    def initialize_player_interactor(self) -> None:
        """Initialize the VTK surface and install the trackball camera style."""

        self.Initialize()
        self._Iren.SetInteractorStyle(vtkInteractorStyleTrackballCamera())

    def reset_player_camera(self) -> None:
        """Reset the associated renderer camera and request a repaint."""

        renderers = self.GetRenderWindow().GetRenderers()
        renderer = renderers.GetFirstRenderer() if renderers.GetNumberOfItems() else self.renderer
        renderer.ResetCamera()
        self.GetRenderWindow().Render()
        self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_R:
            self.reset_player_camera()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        """Forward a Qt6 mouse press using the active Player mapping."""

        ctrl, shift = self._GetCtrlShift(event)
        if self.mode == "2D":
            # Trackball-camera interprets Shift+left as pan.  This is the
            # legacy CC3D 2-D behavior and prevents rotation.
            shift = True

        repeat = 1 if event.type() == QEvent.Type.MouseButtonDblClick else 0
        self._setEventInformation(
            event.position().x(),
            event.position().y(),
            ctrl,
            shift,
            chr(0),
            repeat,
            None,
        )
        self._ActiveButton = event.button()

        if self._ActiveButton == Qt.MouseButton.LeftButton:
            self._Iren.LeftButtonPressEvent()
        elif self._ActiveButton == Qt.MouseButton.RightButton:
            if self.mode == "3D":
                self._Iren.MiddleButtonPressEvent()
            else:
                self._Iren.RightButtonPressEvent()
        elif self._ActiveButton == Qt.MouseButton.MiddleButton:
            if self.mode == "3D":
                self._Iren.RightButtonPressEvent()
            else:
                self._Iren.MiddleButtonPressEvent()

    def mouseReleaseEvent(self, event) -> None:
        """Release the VTK button corresponding to the active mapping."""

        ctrl, shift = self._GetCtrlShift(event)
        self._setEventInformation(
            event.position().x(),
            event.position().y(),
            ctrl,
            shift,
            chr(0),
            0,
            None,
        )

        if self._ActiveButton == Qt.MouseButton.LeftButton:
            self._Iren.LeftButtonReleaseEvent()
        elif self._ActiveButton == Qt.MouseButton.RightButton:
            if self.mode == "3D":
                self._Iren.MiddleButtonReleaseEvent()
            else:
                self._Iren.RightButtonReleaseEvent()
        elif self._ActiveButton == Qt.MouseButton.MiddleButton:
            if self.mode == "3D":
                self._Iren.RightButtonReleaseEvent()
            else:
                self._Iren.MiddleButtonReleaseEvent()
