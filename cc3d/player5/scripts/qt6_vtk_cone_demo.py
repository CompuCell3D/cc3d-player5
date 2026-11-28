"""Minimal PyQt6 + VTK Qt interactor smoke test.

Run with the CC3D environment, for example:

    python -m cc3d.player5.scripts.qt6_vtk_cone_demo

The demo intentionally uses Qt's event loop and does not call
``QVTKRenderWindowInteractor.Start()``.  The VTK interactor is embedded in a
normal Qt window and Qt drives repaint and timer events.
"""

from __future__ import annotations

import sys
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# VTK 9.7 reads the QVTK base class from vtkmodules.qt.  Select the Qt-owned
# OpenGL surface before importing QVTKRenderWindowInteractor.
import vtkmodules.qt

vtkmodules.qt.QVTKRWIBase = "QOpenGLWidget"

# Register the VTK rendering and interaction backends before creating objects.
from vtkmodules import vtkInteractionStyle, vtkRenderingOpenGL2  # noqa: F401
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkFiltersSources import vtkConeSource, vtkSphereSource
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkPolyDataMapper,
    vtkRenderer,
)


class ConeGraphicsWindow(QMainWindow):
    """Top-level graphics window, matching the macOS Player layout."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Graphics 0")
        self.resize(520, 520)

        vtk_widget = QVTKRenderWindowInteractor()
        self.vtk_widget = vtk_widget
        self.setCentralWidget(vtk_widget)
        self._setup_scene()
        self.showing_cone = True

    def initialize_vtk(self) -> None:
        # The window must already be visible so Cocoa has created the native
        # QOpenGLWidget surface. Qt owns the event loop; never call Start().
        self.vtk_widget.Initialize()
        self.renderer.ResetCamera()
        self.vtk_widget.GetRenderWindow().Render()

    def toggle_actor(self) -> bool:
        """Replace the displayed cone with a sphere, or restore the cone."""

        if self.showing_cone:
            self.renderer.RemoveActor(self.cone_actor)
            self.renderer.AddActor(self.sphere_actor)
        else:
            self.renderer.RemoveActor(self.sphere_actor)
            self.renderer.AddActor(self.cone_actor)

        self.showing_cone = not self.showing_cone
        self.renderer.ResetCamera()
        self.vtk_widget.GetRenderWindow().Render()
        self.vtk_widget.update()
        return self.showing_cone

    def _setup_scene(self) -> None:
        cone = vtkConeSource()
        cone.SetResolution(48)
        cone.SetHeight(3.0)
        cone.SetRadius(1.25)
        cone.Update()

        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(cone.GetOutputPort())

        actor = vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(0.2, 0.65, 0.95)

        sphere = vtkSphereSource()
        sphere.SetThetaResolution(48)
        sphere.SetPhiResolution(24)
        sphere.SetRadius(1.5)

        sphere_mapper = vtkPolyDataMapper()
        sphere_mapper.SetInputConnection(sphere.GetOutputPort())

        sphere_actor = vtkActor()
        sphere_actor.SetMapper(sphere_mapper)
        sphere_actor.GetProperty().SetColor(0.95, 0.45, 0.15)

        renderer = vtkRenderer()
        renderer.SetBackground(0.08, 0.10, 0.14)
        renderer.AddActor(actor)
        self.renderer = renderer
        self.cone_actor = actor
        self.sphere_actor = sphere_actor
        self.vtk_widget.GetRenderWindow().AddRenderer(renderer)


def main() -> int:
    app = QApplication(sys.argv)
    main_window = QMainWindow()
    main_window.setWindowTitle("PyQt6 + VTK cone demo")
    main_window.resize(900, 700)

    controls = QWidget()
    controls_layout = QVBoxLayout(controls)
    controls_layout.addWidget(QLabel("Main CC3D-style window"))
    toggle_button = QPushButton("Replace cone with sphere")
    controls_layout.addWidget(toggle_button)
    controls_layout.addStretch()
    main_window.setCentralWidget(controls)

    graphics_window = ConeGraphicsWindow()
    toggle_button.clicked.connect(
        lambda: toggle_button.setText(
            "Replace sphere with cone"
            if not graphics_window.toggle_actor()
            else "Replace cone with sphere"
        )
    )
    main_window.show()
    graphics_window.show()
    graphics_window.move(main_window.x() + main_window.width() + 20, main_window.y())

    # Let Cocoa/Qt create the native OpenGL surface before initializing VTK.
    QTimer.singleShot(100, graphics_window.initialize_vtk)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
