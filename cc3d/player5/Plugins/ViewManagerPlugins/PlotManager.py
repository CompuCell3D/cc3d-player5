from .PlotWindowInterface import PlotWindowInterface
from cc3d.player5.Graphics.GraphicsWindowData import GraphicsWindowData
from PyQt6 import QtCore
import sys
from cc3d.player5.Graphics.PlotFrameWidget import PlotFrameWidget
import cc3d.player5.Configuration as Configuration
from cc3d.core.enums import *
from cc3d.player5.Plugins.ViewManagerPlugins.PlotManagerBase import PlotManagerBase
from threading import Event


class PlotWindowRequest:
    """Cross-thread request for creating a plot window.

    The request is emitted to the GUI thread.  The simulation thread waits
    only for this request because it needs the newly-created interface as a
    return value.  This deliberately avoids using QMutex as a signal argument
    or unlocking a mutex from a different thread.
    """

    def __init__(self, params):
        self.params = params
        self.done = Event()
        self.result = None
        self.error = None


class PlotManager(QtCore.QObject, PlotManagerBase):

    newPlotWindowSignal = QtCore.pyqtSignal(object)

    def __init__(self, view_manager=None, plot_support_flag=False):
        QtCore.QObject.__init__(self, None)
        PlotManagerBase.__init__(self, view_manager, plot_support_flag)

        self.plotWindowList = []
        self.signalsInitialized = False

    def reset(self):
        self.plotWindowList = []

    def init_signal_and_slots(self):
        # since initSignalAndSlots can be called in SimTabView multiple times
        # (after each simulation restart) we have to ensure that signals are connected only once
        # otherwise there will be an avalanche of signals - each signal for each additional
        # simulation run this will cause lots of extra windows to pop up

        if not self.signalsInitialized:
            self.newPlotWindowSignal.connect(self.process_request_for_new_plot_window)
            self.signalsInitialized = True

    def restore_plots_layout(self):
        """
        This function restores plot layout - it is called from CompuCellSetup.py inside mainLoopNewPlayer function
        :return:
        """

        windows_layout_dict = Configuration.getSetting('WindowsLayout')

        if not windows_layout_dict:
            return

        for winId, win in self.vm.win_inventory.getWindowsItems(PLOT_WINDOW_LABEL):
            plot_frame_widget = win.widget()

            # plot_frame_widget.plotInterface is a weakref
            plot_interface = plot_frame_widget.plotInterface()

            # if weakref to plot_interface is None we ignore such window
            if not plot_interface:
                continue

            if str(plot_interface.title) in list(windows_layout_dict.keys()):
                window_data_dict = windows_layout_dict[str(plot_interface.title)]

                gwd = GraphicsWindowData()
                gwd.fromDict(window_data_dict)

                if gwd.winType != 'plot':
                    return
                win.resize(gwd.winSize)
                win.move(gwd.winPosition)
                win.setWindowTitle(plot_interface.title)

    def get_new_plot_window(self, obj=None):
        """
        Returns recently added plot window
        :param obj:
        :return:
        """

        if obj is None:
            message = "You are most likely using old syntax for scientific plots. " \
                      "When adding new plot window please use " \
                      "the following updated syntax:" \
                      "self.pW = self.addNewPlotWindow" \
                      "(_title='Average Volume And Surface',_xAxisTitle='MonteCarlo Step (MCS)'," \
                      "_yAxisTitle='Variables', _xScaleType='linear',_yScaleType='linear')"

            raise RuntimeError(message)

        request = PlotWindowRequest(obj)
        self.newPlotWindowSignal.emit(request)
        request.done.wait()

        if request.error is not None:
            raise request.error

        return request.result

    def get_plot_windows_layout_dict(self):
        windows_layout = {}

        for winId, win in self.vm.win_inventory.getWindowsItems(PLOT_WINDOW_LABEL):
            plot_frame_widget = win.widget()
            # getting weakref
            plot_interface = plot_frame_widget.plotInterface()
            if not plot_interface:
                continue

            gwd = GraphicsWindowData()
            gwd.sceneName = plot_interface.title
            gwd.winType = 'plot'
            plot_window = plot_interface.plotWindow
            mdi_plot_window = win
            gwd.winSize = mdi_plot_window.size()
            gwd.winPosition = mdi_plot_window.pos()

            windows_layout[gwd.sceneName] = gwd.toDict()

        return windows_layout

    def process_request_for_new_plot_window(self, request):
        """Create the plot window in the GUI thread and complete the request."""

        try:
            obj = request.params
            plot_frame_widget = PlotFrameWidget(self.vm, **obj)

            # Showing the widget before it is inserted into its managed subwindow
            # creates a transient child window on macOS. That transient window can
            # disturb the main-window dock layout, making the Console dock rigid.
            # Linux still needs the early show for the plot to initialize correctly.
            if not sys.platform.startswith("darwin"):
                plot_frame_widget.show()

            mdi_plot_window = self.vm.addSubWindow(plot_frame_widget)

            mdi_plot_window.setWindowTitle(obj['title'])
            # this actually resizes the plot window, not calls inside PlotFrameWidget constructor
            mdi_plot_window.resize(plot_frame_widget.sizeHint())

            suggested_win_pos = self.vm.suggested_window_position()

            if suggested_win_pos.x() != -1 and suggested_win_pos.y() != -1:
                mdi_plot_window.move(suggested_win_pos)

            self.vm.lastActiveRealWindow = mdi_plot_window

            plot_frame_widget.show()

            plot_window_interface = PlotWindowInterface(plot_frame_widget)
            self.plotWindowList.append(plot_window_interface)
            request.result = plot_window_interface

        except Exception as exc:
            request.error = exc
        finally:
            request.done.set()
