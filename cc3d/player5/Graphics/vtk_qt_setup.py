"""Central Qt6/VTK setup for the Player graphics widgets."""

from __future__ import annotations


_configured = False


def configure_vtk_qt() -> None:
    """Configure VTK's Qt wrapper before importing QVTK classes.

    VTK constructs ``QVTKRenderWindowInteractor`` with the base class selected
    in ``vtkmodules.qt``.  Qt6 requires the Qt-owned OpenGL surface here.
    This function must run before importing
    ``vtkmodules.qt.QVTKRenderWindowInteractor``; importing that class first
    fixes the wrapper's base class too early.
    """

    global _configured
    if _configured:
        return

    import vtkmodules.qt

    vtkmodules.qt.QVTKRWIBase = "QOpenGLWidget"

    # Importing these modules registers VTK's OpenGL renderer and interaction
    # style with the object factory before any render window is created.
    from vtkmodules import vtkInteractionStyle, vtkRenderingOpenGL2  # noqa: F401

    _configured = True
