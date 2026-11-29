"""Minimal PyQt6/VTK actor-picker demo.

Click an actor to highlight it red.  The widget uses the shared CC3D Player
interaction adapter, so left-drag rotates, right-drag translates, middle-drag
zooms, and ``R`` resets the camera.
"""

from __future__ import annotations

import sys

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

from cc3d.player5.Utilities.PlayerInteractionWidget import PlayerInteractionWidget
from vtkmodules import vtkRenderingOpenGL2  # noqa: F401
from vtkmodules.vtkFiltersSources import vtkConeSource, vtkCubeSource
from vtkmodules.vtkRenderingCore import vtkActor, vtkCellPicker, vtkPolyDataMapper


class ActorPickerWidget(PlayerInteractionWidget):
    """Player interaction widget that highlights the actor under the cursor."""

    def __init__(self, parent=None) -> None:
        super().__init__(mode="3D", parent=parent)
        self.picker = vtkCellPicker()
        self.picked_actor = None
        self.picked_color = None

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.pick_actor(event.position().x(), event.position().y())

    def pick_actor(self, x: float, y: float) -> None:
        """Pick the actor at a Qt widget position and highlight it."""

        pixel_ratio = self.devicePixelRatioF()
        vtk_x = x * pixel_ratio
        vtk_y = (self.height() - y - 1) * pixel_ratio
        self.picker.Pick(vtk_x, vtk_y, 0.0, self.renderer)
        actor = self.picker.GetActor()

        if self.picked_actor is not None and self.picked_color is not None:
            self.picked_actor.GetProperty().SetColor(*self.picked_color)

        self.picked_actor = actor
        self.picked_color = actor.GetProperty().GetColor() if actor is not None else None
        if actor is not None:
            actor.GetProperty().SetColor(1.0, 0.0, 0.0)

        self.GetRenderWindow().Render()
        self.update()


class ActorPickerDemo(QMainWindow):
    """Window containing two pickable VTK actors."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PyQt6 + VTK actor picker demo")
        self.resize(700, 650)

        central = QWidget()
        layout = QVBoxLayout(central)
        self.setCentralWidget(central)

        layout.addWidget(QLabel("Click an actor to highlight it. R resets the camera."))
        self.graphics = ActorPickerWidget()
        layout.addWidget(self.graphics)

        reset_button = QPushButton("Reset camera")
        reset_button.clicked.connect(self.graphics.reset_player_camera)
        layout.addWidget(reset_button)

        self._setup_scene()

    def initialize_vtk(self) -> None:
        self.graphics.initialize_player_interactor()
        self.graphics.renderer.ResetCamera()
        self.graphics.GetRenderWindow().Render()

    def _setup_scene(self) -> None:
        self.graphics.renderer.SetBackground(0.08, 0.10, 0.14)
        self.graphics.GetRenderWindow().AddRenderer(self.graphics.renderer)

        cone = vtkConeSource()
        cone.SetResolution(32)
        cone.SetCenter(-1.5, 0.0, 0.0)
        cone_mapper = vtkPolyDataMapper()
        cone_mapper.SetInputConnection(cone.GetOutputPort())
        cone_actor = vtkActor()
        cone_actor.SetMapper(cone_mapper)
        cone_actor.GetProperty().SetColor(0.2, 0.65, 0.95)

        cube = vtkCubeSource()
        cube.SetCenter(1.5, 0.0, 0.0)
        cube.SetXLength(2.0)
        cube.SetYLength(2.0)
        cube.SetZLength(2.0)
        cube_mapper = vtkPolyDataMapper()
        cube_mapper.SetInputConnection(cube.GetOutputPort())
        cube_actor = vtkActor()
        cube_actor.SetMapper(cube_mapper)
        cube_actor.GetProperty().SetColor(0.95, 0.45, 0.15)

        self.graphics.renderer.AddActor(cone_actor)
        self.graphics.renderer.AddActor(cube_actor)


def main() -> int:
    app = QApplication(sys.argv)
    window = ActorPickerDemo()
    window.show()
    QTimer.singleShot(100, window.initialize_vtk)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
