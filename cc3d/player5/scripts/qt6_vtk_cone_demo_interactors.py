"""PyQt6/VTK interaction experiment for the CC3D Player migration.

The window contains two independent VTK widgets:

* 2-D: left-drag is forced into VTK's pan operation, middle-drag pans, and
  right-drag zooms.  Rotation is not available.  Press ``R`` to reset the
  camera.
* 3-D: trackball-camera interaction: left-drag rotates, right-drag translates,
  and middle-drag zooms.  Press ``R`` to reset the camera.

The 2-D behavior mirrors the legacy CC3D QVTK wrapper.  That wrapper sent a
mouse press with ``Shift`` forced on in 2-D; VTK's trackball-camera style then
interprets the left button as pan rather than rotation.  This script adapts
the installed VTK 9.7 QVTK widget without importing the old PyQt5-era local
QVTK implementations.
"""

from __future__ import annotations

import sys

from PyQt6.QtCore import QEvent, QTimer, Qt
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMainWindow, QVBoxLayout, QWidget

# Select the Qt-owned OpenGL surface before importing the VTK Qt widget.
import vtkmodules.qt

vtkmodules.qt.QVTKRWIBase = "QOpenGLWidget"

from vtkmodules import vtkInteractionStyle, vtkRenderingOpenGL2  # noqa: F401
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkFiltersSources import vtkConeSource, vtkPlaneSource
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera
from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper, vtkRenderer


class PlayerInteractionWidget(QVTKRenderWindowInteractor):
    """QVTK widget with the legacy CC3D 2-D/3-D mouse conventions."""

    def __init__(self, mode: str, parent: QWidget | None = None) -> None:
        if mode not in {"2D", "3D"}:
            raise ValueError(f"Unsupported interaction mode: {mode}")
        self.mode = mode
        self.renderer = vtkRenderer()
        super().__init__(parent)

    def setMouseInteractionSchemeTo2D(self) -> None:
        """Constrain mouse presses to the legacy 2-D interaction scheme."""

        self.mode = "2D"

    def setMouseInteractionSchemeTo3D(self) -> None:
        """Select standard trackball-camera interaction for 3-D."""

        self.mode = "3D"

    def initialize_scene(self) -> None:
        """Initialize VTK after Qt has created the native OpenGL surface."""

        self.Initialize()
        self._Iren.SetInteractorStyle(vtkInteractorStyleTrackballCamera())
        self.renderer.ResetCamera()
        self.GetRenderWindow().Render()

    def reset_camera(self) -> None:
        """Restore this widget's default camera position and render it."""

        self.renderer.ResetCamera()
        self.GetRenderWindow().Render()
        self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_R:
            self.reset_camera()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        """Forward a Qt6 mouse press using the selected 2-D/3-D mapping."""

        ctrl, shift = self._GetCtrlShift(event)
        if self.mode == "2D":
            shift = True

        repeat = 1 if event.type() == QEvent.Type.MouseButtonDblClick else 0
        x = event.position().x()
        y = event.position().y()
        self._setEventInformation(x, y, ctrl, shift, chr(0), repeat, None)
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
        """Release the VTK button corresponding to the active mouse mapping."""

        ctrl, shift = self._GetCtrlShift(event)
        x = event.position().x()
        y = event.position().y()
        self._setEventInformation(x, y, ctrl, shift, chr(0), 0, None)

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


class InteractionDemo(QMainWindow):
    """Window containing side-by-side constrained 2-D and 3-D examples."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PyQt6 + VTK interaction styles")
        self.resize(1100, 600)

        central = QWidget()
        layout = QHBoxLayout(central)
        self.setCentralWidget(central)

        self.widget_2d = PlayerInteractionWidget("2D")
        self.widget_3d = PlayerInteractionWidget("3D")
        self._setup_2d_scene()
        self._setup_3d_scene()

        left = QVBoxLayout()
        left.addWidget(QLabel("2D: left-drag pans, middle-drag pans, right-drag zooms; R resets"))
        left.addWidget(self.widget_2d)
        layout.addLayout(left)

        right = QVBoxLayout()
        right.addWidget(QLabel("3D: left-drag rotates, right-drag translates, middle-drag zooms; R resets"))
        right.addWidget(self.widget_3d)
        layout.addLayout(right)

    def initialize_vtk(self) -> None:
        """Initialize both widgets after the top-level window is visible."""

        self.widget_2d.initialize_scene()
        self.widget_3d.initialize_scene()

    def _setup_2d_scene(self) -> None:
        self.widget_2d.renderer.SetBackground(0.08, 0.10, 0.14)
        self.widget_2d.GetRenderWindow().AddRenderer(self.widget_2d.renderer)

        for x, color in ((-1.2, (0.15, 0.75, 0.95)), (1.2, (0.95, 0.45, 0.15))):
            plane = vtkPlaneSource()
            plane.SetOrigin(x - 0.8, -0.8, 0.0)
            plane.SetPoint1(x + 0.8, -0.8, 0.0)
            plane.SetPoint2(x - 0.8, 0.8, 0.0)

            mapper = vtkPolyDataMapper()
            mapper.SetInputConnection(plane.GetOutputPort())

            actor = vtkActor()
            actor.SetMapper(mapper)
            actor.GetProperty().SetColor(*color)
            self.widget_2d.renderer.AddActor(actor)

        camera = self.widget_2d.renderer.GetActiveCamera()
        camera.ParallelProjectionOn()
        camera.SetPosition(0.0, 0.0, 10.0)
        camera.SetFocalPoint(0.0, 0.0, 0.0)
        camera.SetViewUp(0.0, 1.0, 0.0)

    def _setup_3d_scene(self) -> None:
        self.widget_3d.renderer.SetBackground(0.08, 0.10, 0.14)
        self.widget_3d.GetRenderWindow().AddRenderer(self.widget_3d.renderer)

        cone = vtkConeSource()
        cone.SetResolution(48)
        cone.SetHeight(3.0)
        cone.SetRadius(1.25)

        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(cone.GetOutputPort())

        actor = vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(0.2, 0.65, 0.95)
        self.widget_3d.renderer.AddActor(actor)


def main() -> int:
    app = QApplication(sys.argv)
    window = InteractionDemo()
    window.show()
    QTimer.singleShot(100, window.initialize_vtk)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
