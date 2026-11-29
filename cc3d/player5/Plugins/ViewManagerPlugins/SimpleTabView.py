# todo - change settings core name to _-settings_3.0.sqlite
# todo - check if cml replay or regular simulation always exits cleanly right now
# todo there is a segfault after several repeated opens of simulations

# -*- coding: utf-8 -*-
import os
import argparse
import sys
import re
import xml
from pathlib import Path
from collections import OrderedDict
from PyQt6.QtCore import *
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import *
from PyQt6.QtCore import QCoreApplication
import cc3d
from cc3d.core.enums import *
from os.path import basename, dirname, join
from cc3d.player5.enums import FIELD_TYPES, PLANES, PlayerType, ViewManagerType
from cc3d.player5.ViewManager.SimpleViewManager import SimpleViewManager
from cc3d.player5.Graphics.GraphicsFrameWidget import GraphicsFrameWidget
from cc3d.player5.Utilities.SimModel import SimModel
from cc3d.player5.Configuration.ConfigurationDialog import ConfigurationDialog
import cc3d.player5.Configuration as Configuration
import cc3d.core.DefaultSettingsData as settings_data
from cc3d.core.BasicSimulationData import BasicSimulationData
from cc3d.core.CompiledSteppableAutoCompiler import (
    build_output_path,
    compiled_steppable_build_plan,
    compiled_steppable_sources_from_cc3d,
    compiled_steppable_project_status,
)
from cc3d.scripts.compile_steppable import clean_compiled_steppable_artifacts
from cc3d.core.CompiledSteppableCompilerSettings import auto_compile_enabled
from cc3d.player5.Graphics.GraphicsWindowData import GraphicsWindowData
from cc3d.player5.Simulation.CMLResultReader import CMLResultReader
from cc3d.player5.Simulation.SimulationThread import SimulationThread
from cc3d.player5.Launchers.param_scan_dialog import ParamScanDialog
from cc3d.player5.Plugins.ViewManagerPlugins.ScreenshotDescriptionBrowser import ScreenshotDescriptionBrowser
from cc3d.player5.Plugins.ViewManagerPlugins.simulation_settings_manager import SimulationSettingsManager
from cc3d.player5.Plugins.ViewManagerPlugins.compile_ui import (
    CompiledSteppableCompileDialog,
    CompiledSteppablesDialog,
)
from cc3d.core.GraphicsUtils.utils import extract_address_int_from_vtk_object
from cc3d.player5 import Graphics
from cc3d.core import XMLUtils
from cc3d.player5.styles.StyleManager import get_theme_names
from cc3d.core.logging import get_logger


from .PlotManagerSetup import create_plot_manager
from .PopupWindowManagerSetup import create_popup_window_manager
from .WidgetManager import WidgetManager
from cc3d.cpp import PlayerPython, CompuCell
from cc3d.core.CMLFieldHandler import CMLFieldHandler
from . import ScreenshotManager
import vtk
from cc3d import CompuCellSetup
from cc3d.core.RollbackImporter import RollbackImporter
from cc3d.CompuCellSetup.readers import readCC3DFile
from cc3d.CompuCellSetup.simulation_utils import str_to_int_container
from cc3d.CompuCellSetup.utils import SCREENSHOT_SUBDIR
from typing import Union, Optional
from cc3d.player5.Utilities.unzipper import Unzipper
from cc3d.player5.Utilities import show_formatted_error_messagebox, show_text_messagebox
from weakref import ref
from subprocess import Popen
from cc3d.player5.Utilities.terminal import Terminal
from cc3d.player5.Plugins.ViewManagerPlugins.MovieMediator import makeMovieWithSettings, setupMovieStatusHandler
from cc3d.player5.Plugins.ViewManagerPlugins.MovieGeneratorDialog import MovieGeneratorDialog


MODULENAME = '---- SimpleTabView.py: '

# turning off vtkWindows console output
vtk.vtkObject.GlobalWarningDisplayOff()

try:
    python_module_path = os.environ["PYTHON_MODULE_PATH"]
    appended = sys.path.count(python_module_path)
    if not appended:
        sys.path.append(python_module_path)
    from cc3d import CompuCellSetup
except (KeyError, ImportError):
    print('Ignoring initial imports')

# *********** TODO
# 1. add example with simplified plots
# 2. ADD WEAKREF TO PLOT FRAME WIDGET< PLOT INTERFACE CARTESIAN ETC...
# 4. CHECK IF IT IS NECESSARY TO FIX CLOSE EVENTS AND REMOVE GRAPHICS WIDGET PLOT WIDGET FROM ANY TYPE OF REGISTRIES -
# for QDockWindows this is taken care of , for MDI have to implement automatic removal from registries
# 7. get rid of multiple calls to pde from twedit++
# 9. Add parameter annotation self.lengthConstraintPlugin.setLengthConstraintData(cell,20,20)
# 10. figure out how to use named attributes for swig generated functions- quick way is to extend plugin object
# with python call which in turn calls swig annotated fcn
# 11. update mitosis generation add clone attributes to twedit


if Configuration.getSetting('FloatingWindows'):
    from .MainArea import MainArea
else:
    from .MainAreaMdi import MainArea


class SimpleTabView(MainArea, SimpleViewManager):
    configsChanged = pyqtSignal()

    # used to trigger redraw after config changed
    redoCompletedStepSignal = pyqtSignal()

    # stop request
    stopRequestSignal = pyqtSignal()
    justStopRequestSignal = pyqtSignal()
    # requestRelaunch = pyqtSignal(str, str)  # emits project path and action (or '', 'run')
    requestRelaunch = pyqtSignal(str, str, int)  # emits project path and action (or '', 'run', '47406')

    def __init__(self, parent):

        # QMainWindow -> UI.UserInterface
        self.UI = parent

        SimpleViewManager.__init__(self, parent)
        MainArea.__init__(self, stv=self, ui=parent)
        self.num_runs = 0

        self.__createStatusBar()
        self.__setConnects()

        self.close_clicked = False
        # holds ptr (stored as long int) to original cerr stream buffer
        self.cerrStreamBufOrig = None

        # turning off vtk debug output. This requires small modification to the vtk code itself.
        # Files affected vtkOutputWindow.h vtkOutputWindow.cxx vtkWin32OutputWindow.h vtkWin32OutputWindow.cxx
        if hasattr(vtk.vtkOutputWindow, "setOutputToWindowFlag"):
            vtk_output = vtk.vtkOutputWindow.GetInstance()
            vtk_output.setOutputToWindowFlag(False)

        self.rollbackImporter = None

        # stores parsed command line arguments
        self.cml_args = None
        # optional port for connecting Twedit++ to Player
        self.port = -1

        # object responsible for creating/managing plot windows so they're accessible from steppable level

        self.plotManager = create_plot_manager(self)
        self.popup_window_manager = create_popup_window_manager(self)

        self.widgetManager = WidgetManager(self)

        self.fieldTypes = {}

        self.pluginTab = None
        self.mysim = None

        # gets assigned to SimulationThread down in prepareForNewSimulation()
        self.simulation = None

        # object that manages screenshots
        self.screenshotManager = None

        self.zitems = []

        self.__sim_file_name = ""  # simulation model filename

        self.__fieldType = ("Cell_Field", FIELD_TYPES[0])

        self.__step = 0
        self.log_level = None
        self.log_to_file = False

        self.output_step_max_items = 3
        self.step_output_list = []

        # parsed command line args
        self.cml_args = None

        self.simulationIsStepping = False
        self.simulationIsRunning = False

        self.playerSettingsFileName = ""
        self.resultStorageDirectory = ""
        self.prevOutputDir = ""

        self.latticeType = Configuration.LATTICE_TYPES["Square"]
        self.newDrawingUserRequest = False
        self.completedFirstMCS = False

        self.fieldStorage = None
        self.fieldExtractor = None

        self.customSettingPath = ''
        self.cmlHandlerCreated = False

        self.basicSimulationData = None
        self.saveSettings = True

        self.closePlayerAfterSimulationDone = False

        self.__outputDirectory = ""

        self.__viewManagerType = ViewManagerType.REGULAR
        self.__compiled_steppable_compile_dialog = None
        self.__compiled_steppable_compile_in_progress = False
        self.__compiled_steppable_resume_action = None
        self.__compiled_steppable_status = None
        self.__cli_skip_compiled_steppable_compile = False
        self.__cli_force_compiled_steppable_compile = False

        self.graphicsWindowVisDict = OrderedDict()  # stores visualization settings for each open window

        # self.lastActiveWindow = None
        self.lastPositionMainGraphicsWindow = None
        self.newWindowDefaultPlane = None

        self.cc3dSimulationDataHandler = None

        # for more information on QSignalMapper see Mark Summerfield book "Rapid GUI Development with PyQt"
        self.windowMapper = QSignalMapper(self)
        self.windowMapper.mappedObject.connect(self.set_active_sub_window_custom_slot)

        self.prepare_for_new_simulation(force_generic_initialization=True)

        self.setParams()

        # determine if some relevant plugins are defined in the model
        self.pluginFPPDefined = False  # FocalPointPlasticity
        self.pluginCOMDefined = False  # CenterOfMass

        # Note: we cannot check the plugins here as CompuCellSetup.cc3dXML2ObjConverter.root is not defined

        # nextSimulation holds the name of the file that will be inserted as a new simulation
        # to run after current simulation gets stopped
        self.nextSimulation = ""
        self.dlg = None

        # this means that further refactoring is needed but I leave it for now
        self.cmlReplayManager = None

        # self.screenshot_desc_browser = ScreenshotDescriptionBrowser(stv=self)
        self.screenshot_desc_browser = None

        # Here we are checking for new version - notice we use check interval in order not to perform version checks
        # too often. Default check interval is 7 days
        self.check_version(check_interval=7)
        self.setup_logging()
        self.restore_default_settings_local_flag = False

    def setup_logging(self):
        """
        updates logging settings based on current value of logging and the new value requested via settings.
        Checks if the change in logging configuration is necessary
        """
        log_level_val = getattr(CompuCell, Configuration.getSetting("LogLevel"))
        if log_level_val != self.log_level:
            logger = get_logger()
            logger.enableConsoleLogging(log_level_val)
            self.log_level = log_level_val

        pg = CompuCellSetup.persistent_globals

        log_to_file = Configuration.getSetting("LogToFile")

        if self.log_to_file != log_to_file:
            # look for a change compared to the current setting
            self.log_to_file = log_to_file
        if self.log_to_file:
            if pg.output_directory is not None:
                if not Path(pg.output_directory).exists():
                    pg.create_output_dir()
                logger = get_logger()
                logger.enableFileLogging(str(
                    Path(pg.output_directory).joinpath("simulation.log")), log_level_val)
        else:
            if pg.output_directory is not None:
                logger = get_logger()
                logger.disableFileLogging()


    @property
    def UI(self):
        """
        Parent UserInterface instance

        :return: parent
        :rtype: cc3d.player5.UI.UserInterface.UserInterface
        """
        return self._UI()

    @UI.setter
    def UI(self, _i):
        self._UI = ref(_i)

    @property
    def current_step(self) -> int:
        """
        returns current mcs

        :return:
        """
        return self.__step

    def update_recent_file_menu(self) -> None:
        """
        Updates recent simulations File menu - called on demand only

        :return: None
        """
        menus_dict = self.UI.getMenusDictionary()
        rencent_simulations_menu = menus_dict["recentSimulations"]
        rencent_simulations_menu.clear()
        recent_simulations = Configuration.getSetting("RecentSimulations")

        sim_counter = 1
        for simulationFileName in recent_simulations:
            action_text = self.tr("&%1 %2").format(sim_counter, simulationFileName)
            action = QAction("&%d %s " % (sim_counter, simulationFileName), self)
            rencent_simulations_menu.addAction(action)
            action.setData(QVariant(simulationFileName))
            action.triggered.connect(self.open_recent_sim)

            sim_counter += 1
        return

    def set_active_sub_window_custom_slot(self, window: object) -> None:
        """
        Activates window

        :param window: QDockWidget or QMdiWindow instance
        :return: None
        """

        self.lastActiveRealWindow = window
        self.lastActiveRealWindow.activateWindow()

    def update_active_window_vis_flags(self, window: object = None) -> None:
        """
        Updates graphics visualization dictionary - checks if border, cells fpp links etc should be drawn

        :param window: QDockWidget or QMdiWindow instance - but only for graphics windows
        :return: None
        """

        try:
            if window:
                dict_key = window.winId().__int__()
            else:
                dict_key = self.lastActiveRealWindow.widget().winId().__int__()
        except Exception:
            print('update_active_window_vis_flags():  Could not find any open windows. Ignoring request')
            return

        self.graphicsWindowVisDict[dict_key] = (self.cells_act.isChecked(), self.border_act.isChecked(),
                                                self.cluster_border_act.isChecked(), self.cell_glyphs_act.isChecked(),
                                                self.fpp_links_act.isChecked())

    def update_window_menu(self) -> None:
        """
        Invoked whenever 'Window' menu is clicked.
        It does NOT modify lastActiveWindow directly (setActiveSubWindowCustomSlot does)

        :return: None
        """

        menus_dict = self.UI.getMenusDictionary()
        window_menu = menus_dict["window"]
        window_menu.clear()
        window_menu.addAction(self.new_graphics_window_act)

        window_menu.addAction(self.tile_act)
        window_menu.addAction(self.cascade_act)
        if not self.MDI_ON:
            self.__add_move_windows_to_screen_menu(window_menu)
        if self.MDI_ON:
            window_menu.addAction(self.minimize_all_graphics_windows_act)
            window_menu.addAction(self.restore_all_graphics_windows_act)
        window_menu.addSeparator()

        window_menu.addAction(self.close_active_window_act)
        window_menu.addSeparator()

        # adding graphics windows
        counter = 0
        for win_id, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):

            graphics_widget = win.widget()

            if not graphics_widget:
                # happens with screenshot widget after simulation closes
                continue

            if graphics_widget.is_screenshot_widget:
                continue

            action_text = str("&{0}. {1}").format(counter + 1, win.windowTitle())

            action = window_menu.addAction(action_text)
            action.setCheckable(True)
            my_flag = self.lastActiveRealWindow == win
            action.setChecked(my_flag)

            action.triggered.connect(self.windowMapper.map)

            self.windowMapper.setMapping(action, win)
            counter += 1

        for win_id, win in self.win_inventory.getWindowsItems(PLOT_WINDOW_LABEL):
            action_text = self.tr("&{0}. {1}").format(counter + 1, win.windowTitle())

            action = window_menu.addAction(action_text)
            action.setCheckable(True)
            my_flag = self.lastActiveRealWindow == win
            action.setChecked(my_flag)

            action.triggered.connect(self.windowMapper.map)
            self.windowMapper.setMapping(action, win)
            counter += 1

    def __add_move_windows_to_screen_menu(self, window_menu):
        """
        Adds monitor-placement actions to the Window menu for floating-window layout.

        :param window_menu: Window menu
        :type window_menu: QMenu
        :return: None
        """
        screens = QApplication.screens()
        if len(screens) < 2:
            return

        move_menu = window_menu.addMenu("Move All Windows To Screen")
        for idx, screen in enumerate(screens):
            geometry = screen.availableGeometry()
            action_text = "{0}. {1} ({2}x{3})".format(
                idx + 1,
                screen.name() or "Screen",
                geometry.width(),
                geometry.height()
            )
            action = move_menu.addAction(action_text)
            action.triggered.connect(lambda checked=False, screen_idx=idx: self.move_windows_to_screen(screen_idx))

    def handle_vis_field_created(self, field_name: str, field_type: int, precision_type: str) -> None:
        """
        slot that handles new visualization field creation. This mechanism is necessary to handle fields
        created outside steppable constructor

        :param field_name:
        :param field_type:
        :return:
        """

        # self.fieldTypes[field_name] = FIELD_NUMBER_TO_FIELD_TYPE_MAP[field_type]
        self.fieldTypes[field_name] = FieldProperties(field_name=field_name,
                                                      field_type=FIELD_NUMBER_TO_FIELD_TYPE_MAP[field_type],
                                                      precision_type=precision_type)

        for win_id, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
            graphics_frame = win.widget()
            graphics_frame.update_field_types_combo_box(field_types=self.fieldTypes)

    def add_new_graphics_window(self) -> object:
        """
        callback method to create additional ("Aux") graphics windows

        :return: None
        """

        if not self.simulationIsRunning:
            return None
        self.simulation.drawMutex.lock()

        new_window = GraphicsFrameWidget(parent=None, originatingWidget=self)

        # prepares new window for drawing - mainly sets reference to fieldExtractor
        new_window.initialize_scene()

        new_window.setZoomItems(self.zitems)  # Set zoomFixed parameters

        new_window.hide()

        # this way we update ok_to_draw models
        self.configsChanged.connect(new_window.configs_changed)

        mdi_window = self.addSubWindow(new_window)

        # MDIFIX
        self.lastActiveRealWindow = mdi_window

        self.update_active_window_vis_flags()

        new_window.show()

        self.simulation.drawMutex.unlock()

        new_window.set_connects(self)  # in GraphicsFrameWidget
        new_window.updateGeometry()
        new_window.set_initial_cross_section(self.basicSimulationData)
        new_window.set_field_types_combo_box(self.fieldTypes)

        suggested_win_pos = self.suggested_window_position()

        if suggested_win_pos.x() != -1 and suggested_win_pos.y() != -1:
            mdi_window.move(suggested_win_pos)

        return mdi_window

    def minimize_all_graphics_windows(self) -> None:
        """
        Minimizes all graphics windows. Used ony with MDI window layout

        :return: None
        """

        if not self.MDI_ON: return

        for win_id, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
            if win.widget().is_screenshot_widget:
                continue
            win.showMinimized()

    def restore_all_graphics_windows(self) -> None:
        """
        Restores all graphics windows. Used ony with MDI window layout

        :return: None
        """
        if not self.MDI_ON: return

        for win_id, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
            if win.widget().is_screenshot_widget:
                continue
            win.showNormal()

    def close_active_sub_window_slot(self):
        """
        This method is called whenever a user closes a graphics window - it is a slot for closeActiveWindow action

        :return: None
        """

        active_window = self.activeSubWindow()

        if not active_window:
            return

        active_window.close()

        self.update_window_menu()

    def set_cml_args(self, cml_args: argparse.Namespace):
        """
        storing parsed cml arguments

        :param cml_args: {}
        :return:
        """
        self.cml_args = cml_args

    def override_settings_using_cml_args(self, cml_args: argparse.Namespace) -> dict:
        """
        overrides settings using cml arguments

        :param cml_args:
        :return:
        """
        persistent_globals = CompuCellSetup.persistent_globals
        start_simulation = False

        if cml_args.input:
            self.__sim_file_name = cml_args.input
            start_simulation = True

        if cml_args.noOutput:
            # means user did use --noOutput in the CML and we us it to override settings, otherwise we do nothing
            self.__imageOutput = not cml_args.noOutput

        if cml_args.screenshotOutputDir:
            persistent_globals.set_output_dir(output_dir=cml_args.screenshotOutputDir)
            self.__imageOutput = True

        if cml_args.screenshot_output_frequency >= 0:
            self.__imageOutput = True
            if cml_args.screenshot_output_frequency == 0:
                self.__imageOutput = False
            self.__shotFrequency = cml_args.screenshot_output_frequency

        if cml_args.outputFrequency:
            self.__latticeOutputFlag = True
            self.__latticeOutputFrequency = cml_args.outputFrequency

        if cml_args.playerSettings:
            self.playerSettingsFileName = cml_args.playerSettings

        return {'start_simulation': start_simulation}

    def _prepare_cli_compiled_steppables(self) -> bool:
        """Apply project-scoped compiled-steppable CLI actions before startup."""
        if not self.cml_args or not self.__sim_file_name:
            return True

        force = bool(getattr(self.cml_args, "force_compile_steppables", False))
        clean_only = bool(getattr(self.cml_args, "clean_compiled_steppables", False))
        clean_and_compile = bool(getattr(self.cml_args, "clean_and_compile_steppables", False))
        if not (force or clean_only or clean_and_compile):
            return True

        try:
            if clean_only or clean_and_compile:
                source_paths = compiled_steppable_sources_from_cc3d(self.__sim_file_name)
                removed_count = 0
                for source_path in source_paths:
                    removed_count += len(clean_compiled_steppable_artifacts(build_output_path(source_path)))
                print(f"Cleaned {removed_count} compiled-steppable artifacts for {len(source_paths)} project resources.")

            self.__cli_skip_compiled_steppable_compile = clean_only
            self.__cli_force_compiled_steppable_compile = force or clean_and_compile
            return True
        except Exception as error:
            show_text_messagebox(
                title="Compiled steppable preparation failed",
                message="The simulation was not started.",
                informative_text=str(error),
                parent=self,
            )
            return False

    def process_command_line_options(self, cml_args: argparse.Namespace) -> None:
        """
        initializes player internal variables based on command line input.
        Also if user passes the appropriate option this function may get simulation going directly from command line

        :param cml_args: {}
        :return:
        """

        persistent_globals = CompuCellSetup.persistent_globals
        self.cml_args = cml_args

        persistent_globals.output_file_core_name = cml_args.output_file_core_name
        persistent_globals.parameter_scan_iteration = self.cml_args.parameter_scan_iteration

        # by default this flag is False i.e. we skip MCS=0 and display true configuration
        # however for testing we may need to run MCS to allow proper "alignment" of generated data with
        # reference test data.
        persistent_globals.execute_step_at_mcs_0 = cml_args.execute_step_at_mcs_0

        settings_dict = self.override_settings_using_cml_args(cml_args=self.cml_args)
        start_simulation = settings_dict['start_simulation']

        current_dir = cml_args.currentDir if cml_args.currentDir else ''
        if cml_args.windowSize:
            win_sizes = cml_args.windowSize.split('x')
            width = int(win_sizes[0])
            height = int(win_sizes[1])
            Configuration.setSetting("GraphicsWinWidth", width)
            Configuration.setSetting("GraphicsWinHeight", height)

        self.port = cml_args.port if cml_args.port else -1


        self.closePlayerAfterSimulationDone = cml_args.exitWhenDone

        if cml_args.guiScan:
            # when user uses gui to do parameter scan all we have to do is
            # to set self.closePlayerAfterSimulationDone to True
            self.closePlayerAfterSimulationDone = True

            # we reset max number of consecutive runs to 1 because we want each simulation in parameter scan
            # initiated by the psrun.py script to be an independent run after which player5
            # gets closed and reopened again for the next run
            self.maxNumberOfConsecutiveRuns = 1

        if cml_args.maxNumberOfConsecutiveRuns:
            self.maxNumberOfConsecutiveRuns = cml_args.maxNumberOfConsecutiveRuns

        syntax_error_console = self.UI.console.get_syntax_error_console()
        syntax_error_console.set_player_main_widget(self)

        syntax_error_console.connect_close_cc3d_signal(QApplication.instance().closeAllWindows)

        if syntax_error_console.is_qsci_based():
            self.twedit_act.triggered.connect(syntax_error_console.cc3dSender.establishConnection)

        if self.port != -1:
            syntax_error_console.set_service_port_cc3d_sender(self.port)

        # checking if file path needs to be remapped to point to files in the directories
        # from which run script was called
        sim_file_full_name = os.path.join(current_dir, self.__sim_file_name)

        self.__sim_file_name = sim_file_full_name
        CompuCellSetup.persistent_globals.simulation_file_name = self.__sim_file_name

        if start_simulation and not self._prepare_cli_compiled_steppables():
            return

        if start_simulation:
            if not os.access(self.__sim_file_name, os.F_OK):
                raise FileNotFoundError("Could not find simulation file: " + self.__sim_file_name)

        self.set_title_window_from_sim_fname(widget=self.UI, abs_sim_fname=self.__sim_file_name)

        if self.playerSettingsFileName != '':
            player_settings_full_file_name = os.path.abspath(self.playerSettingsFileName)

            # checking if such a file exists
            if os.access(player_settings_full_file_name, os.F_OK):

                self.playerSettingsFileName = player_settings_full_file_name
            else:
                raise FileNotFoundError(
                    "Could not find playerSettings file: " + self.playerSettingsFileName)

        if start_simulation:
            if cml_args.run_action=="run":
                self.__runSim()
            else:
                self.__stepSim()

    def set_recent_simulation_file(self, file_name: str) -> None:
        """
        sets recent simulation file name

        :param file_name: {str}
        :return: None
        """

        self.__sim_file_name = file_name
        self.set_title_window_from_sim_fname(widget=self.UI, abs_sim_fname=self.__sim_file_name)

        CompuCellSetup.persistent_globals.simulation_file_name = self.__sim_file_name
        QTimer.singleShot(0, self.detect_compiled_steppables)

    def detect_compiled_steppables(self):
        """Inspect the selected project and update the management action."""
        self.__compiled_steppable_status = None
        self.compiled_steppables_act.setEnabled(False)
        if not self.__sim_file_name or Path(self.__sim_file_name).suffix.lower() != ".cc3d":
            return None
        try:
            status = compiled_steppable_project_status(self.__sim_file_name)
        except Exception as error:
            print(f"Could not inspect compiled steppables: {error}")
            return None
        self.__compiled_steppable_status = status
        self.compiled_steppables_act.setEnabled(status.has_compiled_steppables and not self.simulationIsRunning)
        return status

    def open_compiled_steppables_dialog(self):
        if not self.__sim_file_name or self.simulationIsRunning:
            return
        dialog = CompiledSteppablesDialog(
            project_path=self.__sim_file_name,
            simulation_running=self.simulationIsRunning,
            parent=self,
        )
        dialog.exec()
        self.detect_compiled_steppables()

    def reset_control_buttons_and_actions(self) -> None:
        """
        Resets control buttons and actions - called either after simulation is done
        (__cleanAfterSimulation) or in prepareForNewSimulation

        :return: None
        """

        self.run_act.setEnabled(True)
        self.step_act.setEnabled(True)
        self.pause_act.setEnabled(False)
        self.stop_act.setEnabled(False)
        self.open_act.setEnabled(True)
        self.demo_menu_act.setEnabled(True)
        self.open_lds_act.setEnabled(True)
        self.manage_custom_settings_act.setEnabled(False)
        self.pif_from_simulation_act.setEnabled(False)
        self.pif_from_vtk_act.setEnabled(False)
        self.restart_snapshot_from_simulation_act.setEnabled(False)
        self.compiled_steppables_act.setEnabled(False)

    def reset_control_variables(self) -> None:
        """
        Resets control variables - called either after simulation is done (__cleanAfterSimulation) or in
        prepareForNewSimulation

        :return: None
        """

        self.steppingThroughSimulation = False

        self.cmlHandlerCreated = False

        # CompuCellSetup.persistent_globals.simulation_file_name = None

        self.drawingAreaPrepared = False
        self.simulationIsRunning = False

        self.newDrawingUserRequest = False
        self.completedFirstMCS = False

    def prepare_for_new_simulation(self, force_generic_initialization: bool = False, in_stop_fcn: bool = False) -> None:
        """
        This function creates new instance of computational thread and sets various flags
        to initial values i.e. to a state before the beginning of the simulations
        """

        persistent_globals = CompuCellSetup.persistent_globals

        self.reset_control_buttons_and_actions()

        self.steppingThroughSimulation = False

        CompuCellSetup.persistent_globals.view_manager = self

        self.basicSimulationData = BasicSimulationData()

        # this import has to be here not inside is statement to ensure
        # that during switching from playing one type of files to another
        # there is no "missing module" issue due to improper imports

        # from Simulation.CMLResultReader import CMLResultReader

        self.cmlHandlerCreated = False

        # this is used to perform generic preparation for new simulation ,
        # normally called after "stop".
        # If users decide to use *.dml  prepare simulation will be called again with False argument
        if force_generic_initialization:
            persistent_globals.player_type = PlayerType.NEW

        if persistent_globals.player_type == PlayerType.REPLAY:
            self.__viewManagerType = ViewManagerType.REPLAY

            # note that this variable will be the same as self.simulation when doing CMLReplay mode.
            # I keep it under diffferent name to keep track of the places in the code where I am using
            # SimulationThread API and where I use CMLResultReade replay part of the API
            # this means that further refactoring is needed but I leave it for now
            self.cmlReplayManager = self.simulation = CMLResultReader(self)

            self.simulation.extract_lattice_description_info(self.__sim_file_name)

            # filling out basic simulation data
            self.basicSimulationData.fieldDim = self.simulation.fieldDim
            self.basicSimulationData.numberOfSteps = self.simulation.numberOfSteps

            self.cmlReplayManager.initial_data_read.connect(self.initializeSimulationViewWidget)
            self.cmlReplayManager.subsequent_data_read.connect(self.handleCompletedStep)
            self.cmlReplayManager.final_data_read.connect(self.handleSimulationFinished)
            self.stopRequestSignal.connect(self.handleSimulationFinished)


            self.fieldExtractor = PlayerPython.FieldExtractorCML()
            self.fieldExtractor.setFieldDim(self.basicSimulationData.fieldDim)
            if self.latticeType == 1:
                self.fieldExtractor.setLatticeType("Hexagonal")

        else:
            self.__viewManagerType = ViewManagerType.REGULAR

            # have to reinitialize cmlFieldHandler to None
            CompuCellSetup.persistent_globals.cml_field_handler = None

            self.simulation = SimulationThread(self)

            self.simulation.simulationInitializedSignal.connect(self.initializeSimulationViewWidget)
            self.simulation.steppablesStarted.connect(self.runSteppablePostStartPlayerPrep)
            self.simulation.simulationFinished.connect(self.handleSimulationFinished)
            self.simulation.completedStep.connect(self.handleCompletedStep)
            self.simulation.finishRequest.connect(self.handleFinishRequest)
            self.simulation.makeMovieRequest.connect(self.handleAutomaticMovie)
            self.redoCompletedStepSignal.connect(self.simulation.redoCompletedStep)
            self.stopRequestSignal.connect(self.simulation.stop)

            self.plotManager.init_signal_and_slots()
            self.popup_window_manager.init_signal_and_slots()
            self.widgetManager.initSignalAndSlots()

            self.fieldStorage = PlayerPython.FieldStorage()
            self.fieldExtractor = PlayerPython.FieldExtractor()
            self.fieldExtractor.setFieldStorage(self.fieldStorage)

        self.simulation.setCallingWidget(self)

        self.reset_control_variables()

    def prepare_area_for_new_simulation(self) -> None:
        """
        Closes all open windows (from previous simulation) and creates new VTK window for the new simulation

        :return: None
        """

        self.close_all_windows()
        self.add_new_graphics_window()
        # self.add_vtk_window_to_workspace()

    def popup_message(self, title: str, msg: str) -> None:
        """
        displays popup message window

        :param title: {str} title
        :param msg: {str} message
        :return: None
        """
        msg = QMessageBox.warning(self,
                                  title,
                                  msg,
                                  QMessageBox.StandardButton.Ok,
                                  QMessageBox.StandardButton.Ok
                                  )

    def __compiled_steppable_actions(self):
        return (
            self.run_act,
            self.step_act,
            self.open_act,
            self.open_lds_act,
            self.demo_menu_act,
        )

    def __set_compiled_steppable_actions_enabled(self, enabled: bool) -> None:
        for action in self.__compiled_steppable_actions():
            action.setEnabled(enabled)

    def __start_compiled_steppable_compile_if_needed(self, run_action: str) -> bool:
        """
        Starts async compilation for C++ steppables declared by the selected .cc3d project.

        :param run_action: str - action to resume after successful compilation
        :return: bool - True when compilation was started and caller should wait
        """
        if self.__compiled_steppable_compile_in_progress:
            return True

        if self.__cli_skip_compiled_steppable_compile:
            self.__cli_skip_compiled_steppable_compile = False
            return False

        force_compile = self.__cli_force_compiled_steppable_compile
        if not force_compile and not auto_compile_enabled():
            return False

        try:
            plans = compiled_steppable_build_plan(self.__sim_file_name)
        except Exception as error:
            # Build-plan discovery happens before the asynchronous compiler is
            # started. Route discovery failures through the same user-facing
            # notification as compiler failures instead of letting them reach
            # the generic GUI callback handler.
            self.displayStatusInfo("C++ steppable compilation failed")
            show_text_messagebox(
                title="Player Error",
                message="C++ steppable compilation failed.",
                informative_text="Simulation startup was stopped. See details for compiler output.",
                detailed_text=str(error),
                parent=self,
            )
            return True
        if not plans:
            return False

        if not force_compile and not any(plan.needs_compile for plan in plans):
            print("Compiled steppable auto-compile summary:")
            for plan in plans:
                print(f"  [skip] {plan.source_path}")
                print(f"         -> {plan.output_path} ({plan.reason})")
            return False

        self.__compiled_steppable_compile_in_progress = True
        self.__compiled_steppable_resume_action = run_action
        self.__set_compiled_steppable_actions_enabled(False)
        self.displayStatusInfo("Compiling C++ steppables...")

        dialog = CompiledSteppableCompileDialog(
            project_path=self.__sim_file_name,
            force=force_compile,
            parent=self,
        )
        dialog.succeeded.connect(self.__handle_compiled_steppable_compile_success)
        dialog.failed.connect(self.__handle_compiled_steppable_compile_failure)
        dialog.canceled.connect(self.__handle_compiled_steppable_compile_canceled)
        self.__compiled_steppable_compile_dialog = dialog
        dialog.start()
        return True

    def __finish_compiled_steppable_compile(self) -> str:
        run_action = self.__compiled_steppable_resume_action
        self.__compiled_steppable_compile_in_progress = False
        self.__compiled_steppable_resume_action = None
        self.__compiled_steppable_compile_dialog = None
        self.__cli_force_compiled_steppable_compile = False
        self.__set_compiled_steppable_actions_enabled(True)
        return run_action

    def __handle_compiled_steppable_compile_success(self, summary: dict, formatted_summary: str) -> None:
        print(formatted_summary)
        run_action = self.__finish_compiled_steppable_compile()
        self.displayStatusInfo("C++ steppables compiled")
        if run_action == "step":
            QTimer.singleShot(0, self.__stepSim)
        else:
            QTimer.singleShot(0, self.__runSim)

    def __handle_compiled_steppable_compile_failure(self, error: str, formatted_summary: str) -> None:
        print(formatted_summary)
        self.__finish_compiled_steppable_compile()
        self.displayStatusInfo("C++ steppable compilation failed")
        show_text_messagebox(
            title="Player Error",
            message="C++ steppable compilation failed.",
            informative_text="Simulation startup was stopped. See details for compiler output.",
            detailed_text=formatted_summary,
            parent=self,
        )

    def __handle_compiled_steppable_compile_canceled(self) -> None:
        self.__finish_compiled_steppable_compile()
        self.displayStatusInfo("C++ steppable compilation canceled")
        show_text_messagebox(
            title="Player Error",
            message="C++ steppable compilation was interrupted.",
            informative_text="Simulation startup was stopped.",
            detailed_text="The user interrupted automatic compilation of C++ steppables.",
            parent=self,
        )

    def handleErrorMessage(self, _errorType, _traceback_message) -> None:
        """
        Callback function used to display any type of errors from the simulation script.
        Errors are shown in a popup without forcing the syntax error console to open.

        :param _errorType: str - error type
        :param _traceback_message: str - contains full Python traceback
        :return: None
        """
        show_formatted_error_messagebox(
            error_text=_traceback_message,
            parent=self,
        )

        self.__cleanAfterSimulation()

    def handleErrorFormatted(self, _errorMessage):
        """
        Handles preformatted simulation errors without activating the error console.

        :param _errorMessage: str with error message
        :return: None
        """
        CompuCellSetup.error_code = 1

        self.__cleanAfterSimulation()

        show_formatted_error_messagebox(
            error_text=_errorMessage,
            parent=self,
        )

        if self.cml_args.testOutputDir:
            with open(os.path.join(self.cml_args.testOutputDir, 'error_output.txt'), 'w') as fout:
                fout.write('%s' % _errorMessage)

        return

    def processIncommingSimulation(self, _fileName, _stopCurrentSim=False):
        """
        Callback function used to start new simulation. Currently invoked indirectly from the twedit++ when users choose
        "Open In Player" option form the CC3D project in the project context menu

        :param _fileName: str - simulation file name - full path
        :param _stopCurrentSim: bool , flag indicating if current simulation needs to be stopped
        :return: None
        """
        print("processIncommingSimulation = ", _fileName, ' _stopCurrentSim=', _stopCurrentSim)
        persistent_globals = CompuCellSetup.persistent_globals
        # we set all previous cmd args to None to avoid spurious re-initialization based on stale cmd args
        self.cml_args = None

        if _stopCurrentSim:
            startNewSimulation = False
            if not self.simulationIsRunning and not self.simulationIsStepping:
                startNewSimulation = True

            self.__stopSim()

            self.__sim_file_name = os.path.abspath(str(_fileName))  # normalizing path

            self.__sim_file_name = os.path.abspath(self.__sim_file_name)
            persistent_globals.simulation_file_name = os.path.abspath(self.__sim_file_name)

            # CompuCellSetup.simulationFileName = self.__sim_file_name

            if startNewSimulation:
                self.__runSim()
        else:
            self.__sim_file_name = _fileName
            persistent_globals.simulation_file_name = os.path.abspath(self.__sim_file_name)
            self.nextSimulation = _fileName

        self.set_title_window_from_sim_fname(widget=self.UI, abs_sim_fname=str(_fileName))
        # self.UI.setWindowTitle(basename(str(_fileName)) + " - CompuCell3D Player")

    def prepareXMLTreeView(self):
        """
        Initializes model editor tree view of the CC3DML - Model editor is used for steering

        :return: None
        """

        # todo 5 -  restore model view

        self.root_element = CompuCellSetup.persistent_globals.cc3d_xml_2_obj_converter
        self.model = SimModel(self.root_element, self.__modelEditor)

        # hook in simulation thread class to XML model TreeView panel in the GUI - needed for steering
        self.simulation.setSimModel(self.model)

        self.__modelEditor.setModel(self.model)
        self.model.setPrintFlag(True)

    def prepareLatticeDataView(self):
        """
        Initializes widget that displays vtk file names during vtk file replay mode in the Player

        :return: None
        """
        ui = self.UI

        ui.latticeDataModel.setLatticeDataFileList(self.simulation.ldsFileList)
        self.latticeDataModel = ui.latticeDataModel

        # this sets up the model and actually displays model data- so use this function when model is ready to be used

        ui.latticeDataModelTable.setModel(ui.latticeDataModel)

        ui.latticeDataModelTable.setParams()
        self.latticeDataModelTable = ui.latticeDataModelTable

    def __loadSim(self, file):
        """
        Loads simulation

        :param file: str - full path to the CC3D simulation (usually .cc3d file or .dml vtk replay file path) .
        XML and python files are also acceptable options for the simulation but they are deprecated in favor of .cc3d
        :param file:
        :return:
        """


        self.prepare_for_new_simulation(force_generic_initialization=True)

        self.cc3dSimulationDataHandler = None

        file_name = str(self.__sim_file_name)
        CompuCellSetup.persistent_globals.simulation_file_name = self.__sim_file_name
        self.UI.console.bring_up_output_console()

        # have to connect error handler to the signal emitted from self.simulation object
        # TODO changing signals
        self.simulation.errorOccured.connect(self.handleErrorMessage)
        self.simulation.errorFormatted.connect(self.handleErrorFormatted)
        self.simulation.pauseRequest.connect(self.__pauseSim)

        self.simulation.visFieldCreatedSignal.connect(self.handle_vis_field_created)

        if re.match(r".*\.cc3d$", file_name):
            self.__loadCC3DFile(file_name)

            self.UI.toggleLatticeData(False)
            self.UI.toggleModelEditor(True)

        elif re.match(r".*\.dml$", file_name):
            self.__loadDMLFile(file_name=file_name)

        Configuration.setSetting("RecentFile", os.path.abspath(self.__sim_file_name))

        # each loaded simulation has to be passed to a function which updates list of recent files
        Configuration.setSetting("RecentSimulations", os.path.abspath(self.__sim_file_name))

        # setup logging once simulation is loaded and we are set to use simulation-specific settings
        self.setup_logging()

    def __loadDMLFile(self, file_name: str) -> None:
        """
        loads lattice description file and initializes simulation result replay

        :param file_name:
        :return: None
        """


        persistent_globals = CompuCellSetup.persistent_globals

        custom_settings_path = persistent_globals.get_custom_settings_path()
        custom_settings_path_xml = persistent_globals.get_custom_settings_path_xml()
        if custom_settings_path:
            Configuration.initializeCustomSettings(custom_settings_path, custom_settings_path_xml)
        # Let's toggle these off (and not tell the user for now)
        # need to make it possible to save images from .dml/vtk files
        if Configuration.getSetting("LatticeOutputOn"):
            QMessageBox.warning(self, "Message",
                                "Warning: Turning OFF 'Save lattice...' in Preferences",
                                QMessageBox.StandardButton.Ok)
            print('-----------------------')
            print('  WARNING:  Turning OFF "Save lattice" in Preferences|Output')
            print('-----------------------')
            Configuration.setSetting("LatticeOutputOn", False)

        # if Configuration.getSetting("CellGlyphsOn"):
        #     QMessageBox.warning(self, "Message",
        #                         "Warning: Turning OFF 'Vis->Cell Glyphs' ",
        #                         QMessageBox.StandardButton.Ok)
        #     print('-----------------------')
        #     print('  WARNING:  Turning OFF "Vis->Cell Glyphs"')
        #     print('-----------------------')
        #     Configuration.setSetting("CellGlyphsOn", False)
        #     #                self.graphicsWindowVisDict[self.lastActiveWindow.winId()][3] = False
        #     self.cell_glyphs_act.setChecked(False)

        if Configuration.getSetting("FPPLinksOn"):
            QMessageBox.warning(self, "Message",
                                "Warning: Turning OFF 'Vis->FPP Links' ",
                                QMessageBox.StandardButton.Ok)
            print('-----------------------')
            print('  WARNING:  Turning OFF "Vis->FPP Links"')
            print('-----------------------')
            Configuration.setSetting("FPPLinksOn", False)
            #                self.graphicsWindowVisDict[self.lastActiveWindow.winId()][4] = False
            self.fpp_links_act.setChecked(False)

        persistent_globals.player_type = PlayerType.REPLAY
        persistent_globals.cc3d_xml_2_obj_converter = CompuCellSetup.parseXML(file_name)

        self.prepare_for_new_simulation()

        self.UI.toggleLatticeData(True)
        self.UI.toggleModelEditor(False)

        self.prepareLatticeDataView()

    def __loadCC3DFile(self, fileName):
        """
        Loads .cc3d file . loads project-specific settings for the project if such exist or creates them based on the
        global settings stored in ~/.compucell3d. It internally invokes the data reader modules which reads the file
        and populate resources and file paths in CC3DSimulationDataHandler class object.

        :param fileName: str - .cc3d file name
        :return: None
        """

        """
         CC3DSimulationDataHandler class holds the file paths of all the resources and has methods to read the 
        .cc3d file contents
        """

        # Checking if the file is readable otherwise raising an error
        try:
            f = open(fileName, 'r')
            f.close()
        except IOError as e:
            msg = QMessageBox.warning(self, "Not A Valid Simulation File",
                                      "Please make sure <b>%s</b> exists" % fileName,
                                      QMessageBox.StandardButton.Ok)

            raise IOError("%s does not exist" % fileName)

        self.cc3dSimulationDataHandler = readCC3DFile(fileName=fileName)
        # self.cc3dSimulationDataHandler.readCC3DFileFormat(fileName)

        # check if current CC3D version is greater or equal to the version
        # (minimal required version) specified in the project

        current_version = cc3d.get_version_str()
        current_version_int = current_version.replace('.', '')
        project_version = self.cc3dSimulationDataHandler.cc3dSimulationData.version
        project_version_int = project_version.replace('.', '')

        if int(project_version_int) > int(current_version_int):
            msg = QMessageBox.warning(self, "CompuCell3D Version Mismatch",
                                      "Your CompuCell3D version <b>%s</b> might be too old for the project "
                                      "you are trying to run. The least version project requires is <b>%s</b>. "
                                      "You may run project at your own risk" % (
                                          current_version, project_version),
                                      QMessageBox.StandardButton.Ok)

        self.customSettingPath = self.cc3dSimulationDataHandler.cc3dSimulationData.custom_settings_path
        self.customSettingPathXML = self.cc3dSimulationDataHandler.cc3dSimulationData.custom_settings_path_xml
        Configuration.initializeCustomSettings(self.customSettingPath, self.customSettingPathXML)
        self.__paramsChanged()

        pg = CompuCellSetup.persistent_globals
        workspace_dir = Configuration.getSetting('OutputLocation')
        if str(workspace_dir).strip():
            pg.set_workspace_dir(workspace_dir)
        else:
            # setting default workspace
            Configuration.setSetting('OutputLocation', pg.workspace_dir)

        # override settings with command line options
        if self.cml_args is not None:
            self.override_settings_using_cml_args(self.cml_args)

        if self.cc3dSimulationDataHandler.cc3dSimulationData.pythonScript != "":
            self.simulation.setRunUserPythonScriptFlag(True)

        # Else creating a project settings file
        else:
            self.customSettingPath = os.path.abspath(
                os.path.join(self.cc3dSimulationDataHandler.cc3dSimulationData.basePath, 'Simulation',
                             settings_data.SETTINGS_FILE_NAME))

            Configuration.load_or_create_simulation_settings(self.customSettingPath, self.customSettingPathXML)

    def __setConnects(self):
        """
        Sets up signal slot connections for actions

        :return: None
        """
        # QShortcut(QKeySequence("Ctrl+p"), self, self.__dumpPlayerParams)  # Cmd-3 on Mac
        self.run_act.triggered.connect(self.__runSim)
        self.step_act.triggered.connect(self.__stepSim)
        self.pause_act.triggered.connect(self.__pauseSim)
        self.stop_act.triggered.connect(self.__simulationStop)

        self.restore_default_settings_act.triggered.connect(self.restore_default_settings)
        self.restore_default_global_settings_act.triggered.connect(self.restore_default_global_settings)

        self.open_act.triggered.connect(self.__openSimDialog)
        self.compiled_steppables_act.triggered.connect(self.open_compiled_steppables_dialog)
        self.open_lds_act.triggered.connect(self.__openLDSFile)

        # qApp is a member of QtGui. closeAllWindows will cause closeEvent and closeEventSimpleTabView will be called
        self.exit_act.triggered.connect(QApplication.instance().closeAllWindows)

        self.cells_act.triggered.connect(self.__checkCells)
        self.border_act.triggered.connect(self.__checkBorder)
        self.cluster_border_act.triggered.connect(self.__checkClusterBorder)
        self.cell_glyphs_act.triggered.connect(self.__checkCellGlyphs)
        self.fpp_links_act.triggered.connect(self.__checkFPPLinks)

        self.limits_act.triggered.connect(self.__checkLimits)
        self.config_act.triggered.connect(self.__showConfigDialog)
        self.cc3d_output_on_act.triggered.connect(self.__checkCC3DOutput)
        self.reset_camera_act.triggered.connect(self.__resetCamera)
        self.zoom_in_act.triggered.connect(self.zoomIn)
        self.zoom_out_act.triggered.connect(self.zoomOut)

        self.pif_from_simulation_act.triggered.connect(self.__generatePIFFromCurrentSnapshot)
        self.pif_from_vtk_act.triggered.connect(self.__generatePIFFromVTK)
        self.restart_snapshot_from_simulation_act.triggered.connect(self.generate_restart_snapshot)
        self.manage_custom_settings_act.triggered.connect(self.manage_simulation_settings)
        self.screenshot_description_browser_act.triggered.connect(self.open_screenshot_description_browser)

        self.movie_generator_act.triggered.connect(self.generate_simulation_movies)

        # window menu actions
        self.new_graphics_window_act.triggered.connect(self.add_new_graphics_window)

        self.tile_act.triggered.connect(self.tileSubWindows)
        self.cascade_act.triggered.connect(self.cascadeSubWindows)

        self.minimize_all_graphics_windows_act.triggered.connect(self.minimize_all_graphics_windows)
        self.restore_all_graphics_windows_act.triggered.connect(self.restore_all_graphics_windows)

        self.close_active_window_act.triggered.connect(self.close_active_sub_window_slot)
        # self.closeAdditionalGraphicsWindowsAct, triggered self.removeAuxiliaryGraphicsWindows)

        self.configsChanged.connect(self.__paramsChanged)

    def setFieldType(self, _fieldTypeTuple):
        """
        Called from GraphicsFrameWidget

        :param _fieldTypeTuple: tuple with field types
        :return: None
        """
        self.__fieldType = _fieldTypeTuple

    def closeEventSimpleTabView(self, event=None):
        """
        Handles player5 CloseEvent - called from closeEvent in UserInterface.py

        :param event: Qt CloseEvent
        :return: None
        """

        if self.saveSettings:
            Configuration.syncPreferences()
            Configuration.writeAllSettings()
            if self.simulation:
                # # the location of  __cleanAfterSimulation is not coincidental - it is called before we release
                # # the last mutex in the simulation thread
                self.__cleanAfterSimulation()
                self.close_clicked = True

                self.simulation.semPause.tryAcquire()
                self.simulation.semPause.release()
                self.simulation.sem.tryAcquire()
                self.simulation.sem.release()
                self.simulation.finishMutex.tryLock()
                self.simulation.finishMutex.unlock()
                self.simulation.drawMutex.tryLock()
                self.simulation.drawMutex.unlock()

        else:
            self.__cleanAfterSimulation(_exitCode=1)

        self.reset_sim_model()

    def reset_sim_model(self):
        """
        This function resets steering panel. It looks like it is necessary
        with SWIG 4-compiled XMLUtils so that we do not get
        memory leak warning on exit from player. Note this only happened
        on exit and in all likelihood was NOT a memory leak but false positive warning from swig

        """
        self.model = SimModel(None, self.__modelEditor)

        # hook in simulation thread class to XML model TreeView panel in the GUI - needed for steering
        self.simulation.setSimModel(self.model)

        self.__modelEditor.setModel(self.model)


    def read_screenshot_description_file(self, scr_file=None):
        """
        Reads screenshot_description file

        :param scr_file: {str} scr file
        :return: None
        """

        try:
            self.screenshotManager.read_screenshot_description_file(screenshot_fname=scr_file)
        except RuntimeError as e:
            # self.screenshotManager.screenshotDataDict = {}
            self.popup_message(
                title='Error Parsing Screenshot Description',
                msg=str(e))
        except:
            self.screenshotManager.screenshotDataDict = {}
            self.popup_message(
                title='Error Parsing Screenshot Description',
                msg='Could not parse '
                    'screenshot description file {}. Try '
                    'removing old screenshot file and generate new one. No screenshots will be taken'.format(
                    self.screenshotManager.get_screenshot_filename()))

    def initializeSimulationViewWidgetCMLResultReplay(self):
        """
        Initializes PLayer during VTK replay run mode

        :return: None
        """

        self.fieldDim = self.simulation.fieldDim
        self.mysim = self.simulation.sim

        # currently not supported - likely race conditions/synchronization because it works
        # when slowly stepping through the code but crashes during actual run
        # opening screenshot description file

        lattice_type_str = self.simulation.latticeType
        if lattice_type_str in list(Configuration.LATTICE_TYPES.keys()):
            self.latticeType = Configuration.LATTICE_TYPES[lattice_type_str]
        else:
            self.latticeType = Configuration.LATTICE_TYPES["Square"]  # default choice

        # simulationDataIntAddr = self.extractAddressIntFromVtkObject(self.simulation.simulationData)

        simulation_data_int_addr = extract_address_int_from_vtk_object(self.simulation.simulationData)
        self.fieldExtractor.setSimulationData(simulation_data_int_addr)

        # this flag is used to prevent calling  draw function
        # when new data is read from hard drive
        # at this moment new data has been read and is ready to be used
        self.simulation.newFileBeingLoaded = False

        # this fcn will draw initial lattice configuration so data has to be available by then
        # and appropriate pointers set - see line above
        self.prepareSimulationView()

        if self.simulationIsStepping:
            self.__pauseSim()

        self.screenshotManager = ScreenshotManager.ScreenshotManager(self)
        pg = CompuCellSetup.persistent_globals
        pg.screenshot_manager = self.screenshotManager

        self.read_screenshot_description_file()

        self.cmlReplayManager.keep_going()
        self.cmlReplayManager.set_stay_in_current_step(True)

    # def createOutputDirs(self):
    #     """
    #     Creates Simulation output directory
    #     :return:None
    #     """
    #
    #     # todo 5 - restore it
    #     return
    #     #        import pdb; pdb.set_trace()
    #     if self.customScreenshotDirectoryName == "":
    #         (self.screenshotDirectoryName, self.baseScreenshotName) = \
    #             CompuCellSetup.makeSimDir(self.__sim_file_name, self.__outputDirectory)
    #
    #         CompuCellSetup.screenshotDirectoryName = self.screenshotDirectoryName
    #         self.prevOutputDir = self.__outputDirectory
    #
    #     else:
    #         # for parameter scan the directories are created in __loadCC3DFile
    #         if self.singleSimulation:
    #
    #             (self.screenshotDirectoryName, self.baseScreenshotName) = \
    #                 self.makeCustomSimDir(self.customScreenshotDirectoryName, self.__sim_file_name)
    #
    #             CompuCellSetup.screenshotDirectoryName = self.screenshotDirectoryName
    #
    #         else:
    #             self.screenshotDirectoryName = self.parameterScanOutputDir
    #
    #             pScanBaseFileName = os.path.basename(self.__sim_file_name)
    #             pScanBaseFileName, extension = os.path.splitext(pScanBaseFileName)
    #             screenshotSuffix = os.path.basename(self.screenshotDirectoryName)
    #
    #             self.baseScreenshotName = pScanBaseFileName + '_' + screenshotSuffix
    #
    #             # print 'self.baseScreenshotName=',self.baseScreenshotName
    #
    #         if self.screenshotDirectoryName == "":
    #             self.__imageOutput = False  # do not output screenshots when custom directory was not created or already exists
    #
    #             #        if Configuration.getSetting("LatticeOutputOn"):
    #     if not self.cmlHandlerCreated:
    #         #            print MODULENAME,'createOutputDirs():  calling CompuCellSetup.createCMLFieldHandler()'
    #         CompuCellSetup.createCMLFieldHandler()
    #         self.cmlHandlerCreated = True  # rwh
    #
    #     self.resultStorageDirectory = os.path.join(self.screenshotDirectoryName, "LatticeData")
    #
    #     if (self.mysim == None):
    #         print(MODULENAME, '\n\n\n createOutputDirs():  self.mysim is None!!!')  # bad, very bad
    #
    #     CompuCellSetup.initCMLFieldHandler(self.mysim(), self.resultStorageDirectory,
    #                                        self.fieldStorage)  # also creates the /LatticeData dir

    def initializeSimulationViewWidgetRegular(self) -> None:
        """
        Initializes Player during simualtion run mode

        :return: None
        """

        sim = CompuCellSetup.persistent_globals.simulator
        if sim:
            self.fieldDim = sim.getPotts().getCellFieldG().getDim()
            # any references to simulator shuold be weak to avoid possible memory
            # leaks - when not using weak references one has to be super careful
            # to set to Non all references to sim to break any reference cycles
            # weakref is much easier to handle and code is cleaner

            self.mysim = ref(sim)

        simObj = self.mysim()  # extracting object from weakref object wrapper
        if not simObj:
            sys.exit()
            return

        if not self.cerrStreamBufOrig:  # get original cerr stream buffer - do it only once per session
            self.cerrStreamBufOrig = simObj.getCerrStreamBufOrig()

        # if Configuration.getVisualization("CC3DOutputOn"):
        if self.UI.viewmanager.cc3d_output_on_act.isChecked():
            if Configuration.getSetting("UseInternalConsole"):
                # redirecting output from C++ to internal console
                import sip

                # we use __stdout console (see UI/Consile.py) as main output console for both
                # stdout and std err from C++ and Python - sort of internal system console
                stdErrConsole = self.UI.console.get_std_err_console()
                stdErrConsole.clear()
                addr = sip.unwrapinstance(stdErrConsole)

                simObj.setOutputRedirectionTarget(addr)
                # redirecting Python output to internal console
                self.UI.use_internal_console_for_python_output(True)
            else:
                # C++ output goes to system console
                # simObj.setOutputRedirectionTarget(-1)
                simObj.restoreCerrStreamBufOrig(self.cerrStreamBufOrig)
                # Python output goes to system console
                self.UI.enable_python_output(True)
        else:
            # silencing output from C++
            simObj.setOutputRedirectionTarget(0)
            # silencing output from Python
            self.UI.enable_python_output(False)

        self.basicSimulationData.fieldDim = self.fieldDim
        self.basicSimulationData.sim = simObj
        self.basicSimulationData.numberOfSteps = simObj.getNumSteps()

        self.fieldStorage.allocateCellField(self.fieldDim)

        self.fieldExtractor.init(simObj)

        lattice_type_str = CompuCellSetup.simulation_utils.extract_lattice_type()

        if lattice_type_str in list(Configuration.LATTICE_TYPES.keys()):
            self.latticeType = Configuration.LATTICE_TYPES[lattice_type_str]
        else:
            self.latticeType = Configuration.LATTICE_TYPES["Square"]  # default choice

        # initializes cell type data
        self.ui.cell_type_color_map_model.read_cell_type_color_data()
        self.ui.cell_type_color_map_model.set_view_manager(vm=self)

        self.ui.cell_type_color_map_view.setModel(self.ui.cell_type_color_map_model)
        # update_content function gets called each time configsChanged signal gets emitted and we
        # reread entire cell type information at this point - effectively updating cell type color map display
        self.configsChanged.connect(self.ui.cell_type_color_map_view.update_content)

        self.prepareSimulationView()

        self.screenshotManager = ScreenshotManager.ScreenshotManager(self)
        pg = CompuCellSetup.persistent_globals
        pg.screenshot_manager = self.screenshotManager

        self.read_screenshot_description_file()

        if self.simulationIsStepping:
            self.__pauseSim()

        self.prepareXMLTreeView()

    def initializeSimulationViewWidget(self):
        """
        Dispatch function - calls player5 initialization functions
        (initializeSimulationViewWidgetRegular or initializeSimulationViewWidgetCML) depending on the run mode

        :return: None
        """

        self.close_all_windows()

        initializeSimulationViewWidgetFcn = getattr(self, "initializeSimulationViewWidget" +
                                                    str(self.__viewManagerType))
        initializeSimulationViewWidgetFcn()

        # copy simulation files to output directory  for single simulation
        # copying of the simulations files for parameter scan is done in the __loadCC3DFile

        screenshot_directory = CompuCellSetup.persistent_globals.output_directory
        # if self.singleSimulation:
        if self.cc3dSimulationDataHandler and screenshot_directory is not None:
            CompuCellSetup.persistent_globals.copy_simulation_files_to_output_folder(
            custom_output_directory=screenshot_directory)

        self.simulation.sem.tryAcquire()
        self.simulation.sem.release()

    def runSteppablePostStartPlayerPrep(self):
        """
        Handler function runs after steppables executed start functions. Restores window layout for plot windows

        :return: None
        """
        self.setFieldTypes()

        self.simulation.sem.tryAcquire()
        self.simulation.sem.release()

        # restoring plots

        self.plotManager.restore_plots_layout()

        # restoring message windows
        self.popup_window_manager.restore_popup_layout()

        # restore steering panel
        self.restore_steering_panel()

        # updating pauseAt
        pg = CompuCellSetup.persistent_globals
        pg.pause_at = str_to_int_container(s=Configuration.getSetting("PauseAt"), container="dict")

    def handleSimulationFinishedCMLResultReplay(self, _flag=False):
        """
        callback - runs after CML replay mode finished. Cleans after vtk replay

        :param _flag: bool - not used at the moment
        :return: None
        """
        print("responding to self.final_data_read.emit(True)")
        persistent_globals = CompuCellSetup.persistent_globals
        if persistent_globals.player_type == PlayerType.REPLAY:
            self.latticeDataModelTable.prepareToClose()
            # if stepping , we need to release semPause otherwise it will keep blocking when we try to exit the app
            self.simulation.semPause.release()
        self.__cleanAfterSimulation()


    def handleSimulationFinishedRegular(self, _flag=False):
        """
        Callback - called after "regular" simulation finishes

        :param _flag:bool - unused
        :return: None
        """
        print('INSIDE handleSimulationFinishedRegular')
        # if not self.close_clicked:
        self.__cleanAfterSimulation()

    def handleSimulationFinished(self, _flag=False):
        """
        dispatch function for simulation finished event

        :param _flag: bool - unused
        :return: None
        """

        handleSimulationFinishedFcn = getattr(self, "handleSimulationFinished" + str(self.__viewManagerType))
        handleSimulationFinishedFcn(_flag)


    def handleCompletedStepCMLResultReplay(self, _mcs):
        """
        callback - runs after vtk replay step completed.

        :param _mcs: int - current Monte Carlo step
        :return: None
        """

        # synchronization  to allow CMLReader to read data, and report results and then
        # once data is ready drawing can happen.
        self.simulation.drawMutex.lock()

        simulation_data_int_addr = extract_address_int_from_vtk_object(self.simulation.simulationData)

        self.fieldExtractor.setSimulationData(simulation_data_int_addr)
        self.__step = self.simulation.currentStep

        # self.simulation.stepCounter is incremented by one before it reaches this function
        self.latticeDataModelTable.selectRow(self.simulation.stepCounter - 1)

        # there is additional locking inside draw to account for the fact that users may want to draw lattice on demand
        # self.simulation.newFileBeingLoaded=False

        # had to add synchronization here . without it I would get weird behavior in CML replay mode
        self.simulation.drawMutex.unlock()

        # at this moment new data has been read and is ready to be used
        self.__drawField()
        self.simulation.drawMutex.lock()
        # will need to synchronize screenshots with simulation thread .
        # make sure that before simulation thread writes new results all the screenshots are taken

        if self.screenshotManager.has_ad_hoc_screenshots():
            self.screenshotManager.output_screenshots(self.__step)
        elif self.__imageOutput and not (self.__step % self.__shotFrequency):
            self.screenshotManager.output_screenshots(self.__step)

        self.simulation.drawMutex.unlock()

        if self.simulationIsStepping:
            self.__pauseSim()
            self.step_act.setEnabled(True)

        self.simulation.sem.tryAcquire()
        self.simulation.sem.release()

        self.cmlReplayManager.keep_going()

    def process_output_screenshots(self):
        """

        :return: None
        """

        try:
            self.screenshotManager.output_screenshots(mcs=self.__step)
        except KeyError:

            self.screenshotManager.screenshotDataDict = {}
            self.screenshotManager.output_error_flag = True
            self.popup_message(
                title='Error Processing Screenshots',
                msg='Could not output screenshots. It is likely that the screenshot description file was generated '
                    'using incompatible code. '
                    f'You may want to remove the "{SCREENSHOT_SUBDIR}" directory from your project '
                    'and use the camera button to generate a new screenshot file. '
                    'No screenshots will be taken.')

    def handleCompletedStepRegular(self, mcs: int) -> None:
        """
        callback - runs after simulation step completed.

        :param mcs: {int} current Monte Carlo step
        :return: None
        """
        persistent_globals = CompuCellSetup.persistent_globals
        # creating cml field handler in case lattice output is ON
        if self.__latticeOutputFlag and not self.cmlHandlerCreated:
            persistent_globals.cml_field_handler = CMLFieldHandler()
            persistent_globals.cml_field_handler.initialize(field_storage=self.fieldStorage)
            self.cmlHandlerCreated = True

        self.__drawField()
        self.simulation.drawMutex.lock()

        # will need to sync screenshots with simulation thread.
        # Be sure before simulation thread writes new results all the screenshots are taken
        if self.screenshotManager is not None and self.screenshotManager.has_ad_hoc_screenshots():
            self.process_output_screenshots()
        if self.__imageOutput and not (self.__step % self.__shotFrequency):
            if self.screenshotManager:
                self.process_output_screenshots()

        if self.cmlHandlerCreated and self.__latticeOutputFlag and (not self.__step % self.__latticeOutputFrequency):
            CompuCellSetup.persistent_globals.cml_field_handler.write_fields(self.__step)

        self.simulation.drawMutex.unlock()

        if self.simulationIsStepping:
            self.__pauseSim()
            self.step_act.setEnabled(True)

        self.simulation.sem.tryAcquire()
        self.simulation.sem.release()

        # output_console = self.UI.console.getStdErrConsole()
        output_console = self.UI.console
        if persistent_globals.simulator is not None:
            single_step_output = persistent_globals.simulator.get_step_output()

            repeat_flag = False
            if len(self.step_output_list) and self.step_output_list[-1] == single_step_output:
                repeat_flag = True

            # self.output_step_counter > self.output_step_max_items:
            if not repeat_flag:
                self.step_output_list.append(single_step_output)

            if len(self.step_output_list) > self.output_step_max_items:
                self.step_output_list.pop(0)

            out_str = ''
            for s in self.step_output_list:
                out_str += s
            output_console.set_stdout_content(out_str)
            # output_console.setText(out_str)

    def handleCompletedStep(self, mcs: int) -> None:
        """
        Dispatch function for handleCompletedStep functions

        :param mcs: int - current Monte Carlo step
        :return: None
        """

        if not self.completedFirstMCS:
            self.completedFirstMCS = True

        self.__step = mcs

        handle_completed_step_fcn = getattr(self, "handleCompletedStep" + str(self.__viewManagerType))
        handle_completed_step_fcn(mcs)

    def handleFinishRequest(self, _flag):
        """
        Ensures that all the tasks in the GUI thread that need simulator to be alive are completed before proceeding
        further with finalizing the simulation. For example SimpleTabView.py. function handleCompletedStepRegular
        may need a lot of time to output simulations fields and those fields need to have alive simulator otherwise
        accessing to destroyed field will lead to segmentation fault
        Saves Window layout into project settings

        :param _flag: bool - unused
        :return: None
        """

        # we do not save windows layout for simulation replay
        if self.__viewManagerType != ViewManagerType.REPLAY:
            self.__save_windows_layout()

        self.simulation.drawMutex.lock()
        self.simulation.drawMutex.unlock()

        # this releases finish mutex which is a signal to simulation thread that is is OK to finish
        self.simulation.finishMutex.unlock()

    def handleAutomaticMovie(self):
        if Configuration.check_if_setting_exists("AutomaticMovie") and Configuration.getSetting("AutomaticMovie"):
            makeMovieWithSettings()

    def init_simulation_control_vars(self):
        """
        Sets several output-related variables in simulation thread

        :return: None
        """
        self.simulation.screenUpdateFrequency = self.__updateScreen
        self.simulation.imageOutputFlag = self.__imageOutput
        self.simulation.screenshotFrequency = self.__shotFrequency
        self.simulation.latticeOutputFlag = self.__latticeOutputFlag
        self.simulation.latticeOutputFrequency = self.__latticeOutputFrequency

        pg = CompuCellSetup.persistent_globals

        if not Configuration.getSetting('RestartOutputEnable'):
            pg.restart_snapshot_frequency = 0
        else:
            pg.restart_snapshot_frequency = Configuration.getSetting('RestartOutputFrequency')

        pg.restart_multiple_snapshots = Configuration.getSetting('RestartAllowMultipleSnapshots')

        if pg.restart_manager is not None:
            pg.restart_manager.output_frequency = pg.restart_snapshot_frequency
            pg.restart_manager.allow_multiple_restart_directories = pg.restart_multiple_snapshots

    def prepareSimulation(self, run_action:str="run"):
        """
        Prepares simulation - loads simulation, installs rollback importer - to unimport previously used modules

        :return: None
        """
        restart_player_for_new_simulation = Configuration.getSetting("RestartPlayerForNewSimulation")
        if self.num_runs > 0 and restart_player_for_new_simulation:
            print("Restarting Player for new simulation")
            # we expect that  self.__sim_file_name is non-empty at this pooint
            self._restart_with_project(project_path=self.__sim_file_name, run_action=run_action)
            return False

        if not self.drawingAreaPrepared:
            self.reset_sim_model()
            # checking if the simulation file is not an empty string
            if self.__sim_file_name == "":
                msg = QMessageBox.warning(self, "Not A Valid Simulation File",
                                          "Please pick simulation file <b>File->OpenSimulation File ...</b>",
                                          QMessageBox.StandardButton.Ok,
                                          QMessageBox.StandardButton.Ok)
                return False
            file = QFile(self.__sim_file_name)

            try:
                self.__loadSim(file)
            except AssertionError as e:
                print("Assertion Error: ", str(e))

                self.handleErrorMessage("Assertion Error", str(e))

                return False
            except xml.parsers.expat.ExpatError as e:
                # todo 5 - fix this - simulationPaths does not exit
                xml_file_name = CompuCellSetup.simulationPaths.simulationXMLFileName
                print("Error in XML File", "File:\n " + xml_file_name + "\nhas the following problem\n" + e.message)
                self.handleErrorMessage("Error in XML File",
                                        "File:\n " + xml_file_name + "\nhas the following problem\n" + e.message)
            except IOError:
                return False

            self.init_simulation_control_vars()

            # restoring geometry of the UI based on local settings
            if self.cc3dSimulationDataHandler is not None:
                self.customSettingPath = self.cc3dSimulationDataHandler.cc3dSimulationData.custom_settings_path
                self.customSettingPathXML = self.cc3dSimulationDataHandler.cc3dSimulationData.custom_settings_path_xml
                Configuration.initializeCustomSettings(self.customSettingPath, self.customSettingPathXML)
                self.UI.initialize_gui_geometry(allow_main_window_move=False)

            if self.rollbackImporter:
                self.rollbackImporter.uninstall()

            self.rollbackImporter = RollbackImporter()
            # increment run counter
            self.num_runs += 1
            return True

    def start_parameter_scan(self, sim_file_name):
        """

        :param sim_file_name:
        :return: None
        """

        pg = CompuCellSetup.persistent_globals

        param_scan_dialog = ParamScanDialog()
        param_scan_dialog.param_scan_simulation_LE.setText(self.__sim_file_name)

        scan_display_label = Path().joinpath(*Path(self.__sim_file_name).parts[-2:])

        default_output_dir = pg.output_directory
        sim_core = Path(self.__sim_file_name).stem

        proposed_output_dir = Path('').joinpath(Path(default_output_dir).parent,
                                                Path(self.__sim_file_name).stem + 'ParameterScan')

        Path(default_output_dir)

        param_scan_dialog.output_dir_LE.setText(str(proposed_output_dir))

        if param_scan_dialog.exec():
            # starting param scan
            try:
                cml_list = param_scan_dialog.get_cml_list()
            except RuntimeError as e:
                self.handleErrorFormatted(f"Could not run parameter scan: Here is the reason: {str(e)}")
                return
            cmd = ' '.join(cml_list)
            print('executing ', cmd)
            print(cml_list)
            # Popen(cml_list)
            # todo - consider using commented out code to spawne standalone terminal
            # trm = Terminal()
            # trm.execute(terminal='', title=f'Running Paremeter Scan - {scan_display_label}',
            #             script=['dir', 'read -n1 -rsp press\\ any\\ key\\ to\\ continue\\ ...'],
            #             cwd=None, wait=None, profile=None)


            cc3d_process = Popen(cml_list)
            out, err = cc3d_process.communicate()
            if out:
                print("standard output of subprocess:")
                print(out)
            if err:
                print("standard error of subprocess:")
                print(err)
            print("returncode of param scan command:")

        print('Starting parameter scan')

    def maybe_launch_param_scan(self) -> bool:
        """
        Launches parameter scan if indeed the simulation is a parameter scan otherwise takes no action

        :return: returns True if indeed parameter scan launcher was open
        """

        param_scan_flag = self.check_for_param_scan(sim_file_name=self.__sim_file_name)
        if param_scan_flag:
            self.start_parameter_scan(sim_file_name=self.__sim_file_name)
            return True

        return False

    def __runSim(self):
        """
        Slot that actually runs the simulation

        :return: None
        """

        # when we run simulation we ensure that self.simulation.screenUpdateFrequency
        # is whatever is written in the settings



        self.simulation.screenUpdateFrequency = self.__updateScreen
        self.compiled_steppables_act.setEnabled(False)

        if not self.drawingAreaPrepared:
            if self.maybe_launch_param_scan():
                return

            if self.__start_compiled_steppable_compile_if_needed(run_action="run"):
                return

            prepare_flag = self.prepareSimulation(run_action="run")
            if prepare_flag:
                # todo 5 - self.drawingAreaPrepared is initialized elsewhere this is tmp placeholder and a hack
                self.drawingAreaPrepared = True
                self.restore_default_settings_local_flag = False

            else:
                # when self.prepareSimulation() fails
                return

        if self.__viewManagerType == ViewManagerType.REPLAY:

            self.simulation.semPause.release()  # just in case

            # these flags settings calls have to be executed before self.cmlReplayManager.keepGoing()
            self.simulationIsRunning = True
            self.simulationIsStepping = False

            self.cmlReplayManager.set_run_state(state=RUN_STATE)

            self.cmlReplayManager.keep_going()

            self.run_act.setEnabled(False)
            self.step_act.setEnabled(True)
            self.stop_act.setEnabled(True)
            self.pause_act.setEnabled(True)

            self.open_act.setEnabled(False)
            self.open_lds_act.setEnabled(False)
            self.demo_menu_act.setEnabled(False)

            return
        else:
            if not self.simulationIsRunning:
                self.simulation.start()

                self.simulationIsRunning = True
                self.simulationIsStepping = False

                self.run_act.setEnabled(False)
                self.step_act.setEnabled(True)
                self.stop_act.setEnabled(True)
                self.pause_act.setEnabled(True)
                self.manage_custom_settings_act.setEnabled(True)
                self.pif_from_simulation_act.setEnabled(True)
                self.restart_snapshot_from_simulation_act.setEnabled(True)

                self.open_act.setEnabled(False)
                self.open_lds_act.setEnabled(False)
                self.demo_menu_act.setEnabled(False)
                self.num_runs += 1
            self.steppingThroughSimulation = False

            if self.simulationIsStepping:
                self.simulationIsStepping = False
                self.init_simulation_control_vars()

            if not self.pause_act.isEnabled() and self.simulationIsRunning:
                self.run_act.setEnabled(False)
                self.pause_act.setEnabled(True)
                self.simulation.semPause.release()
                return

    def __stepSim(self):
        """
        Slot that steps through simulation

        :return: None
        """

        # when we step we need to ensure screenUpdateFrequency is 1
        self.simulation.screenUpdateFrequency = 1
        self.compiled_steppables_act.setEnabled(False)

        if not self.drawingAreaPrepared:

            if self.maybe_launch_param_scan():
                return

            if self.__start_compiled_steppable_compile_if_needed(run_action="step"):
                return

            prepare_flag = self.prepareSimulation(run_action="step")
            if prepare_flag:
                # todo 5 - self.drawingAreaPrepared is initialized elsewhere this is tmp placeholder and a hack
                self.drawingAreaPrepared = True
                self.restore_default_settings_local_flag = False
            else:
                # when self.prepareSimulation() fails
                return

        if self.__viewManagerType == ViewManagerType.REPLAY:

            self.simulation.semPause.release()
            self.simulationIsRunning = True
            self.simulationIsStepping = True

            # self.cmlReplayManager.setStepState()
            self.cmlReplayManager.set_run_state(state=STEP_STATE)

            self.cmlReplayManager.step()

            self.stop_act.setEnabled(True)
            self.pause_act.setEnabled(False)
            self.run_act.setEnabled(True)
            self.pif_from_vtk_act.setEnabled(True)

            self.open_act.setEnabled(False)
            self.open_lds_act.setEnabled(False)
            self.demo_menu_act.setEnabled(False)
            return

        else:
            if not self.simulationIsRunning:
                self.simulationIsStepping = True
                self.simulationIsRunning = True

                self.simulation.screenUpdateFrequency = 1
                self.simulation.screenshotFrequency = self.__shotFrequency
                # self.screenshotDirectoryName = ""

                self.run_act.setEnabled(True)
                self.pause_act.setEnabled(False)
                self.stop_act.setEnabled(True)
                self.manage_custom_settings_act.setEnabled(True)
                self.pif_from_simulation_act.setEnabled(True)
                self.restart_snapshot_from_simulation_act.setEnabled(True)
                self.open_act.setEnabled(False)
                self.open_lds_act.setEnabled(False)
                self.demo_menu_act.setEnabled(False)

                self.simulation.start()

            if self.simulationIsRunning and self.simulationIsStepping:
                #            print MODULENAME,'  __stepSim() - 1:'
                self.pause_act.setEnabled(False)
                self.simulation.semPause.release()
                self.step_act.setEnabled(False)
                self.pause_act.setEnabled(False)

                return

            # if Pause button is enabled
            elif self.simulationIsRunning and not self.simulationIsStepping and self.pause_act.isEnabled():
                # transition from running simulation

                self.simulation.screenUpdateFrequency = 1
                self.simulation.screenshotFrequency = self.__shotFrequency
                self.simulationIsStepping = True
                self.step_act.setEnabled(False)
                self.pause_act.setEnabled(False)

            # if Pause button is disabled, meaning the sim is paused:
            elif self.simulationIsRunning and not self.simulationIsStepping and not self.pause_act.isEnabled():
                # transition from paused simulation
                self.simulation.screenUpdateFrequency = 1
                self.simulation.screenshotFrequency = self.__shotFrequency
                self.simulationIsStepping = True

                return

            return

    def _restart_with_project(self, project_path: str, run_action:str="run"):
        """
        Relaunch the Player with the given project and quit the current instance.
        """
        QTimer.singleShot(0, lambda: self.requestRelaunch.emit(project_path, run_action, self.port))

    def requestRedraw(self):
        """
        Responds to request to redraw simulatin snapshots if the simulation is running

        :return: None
        """
        if self.simulationIsRunning or self.simulationIsStepping:
            self.__drawField()

    def drawFieldCMLResultReplay(self) -> None:
        """
        Draws fields during vtk replay mode

        :return: None
        """
        if not self.simulationIsRunning:
            return

        detected_new_request = False
        if self.newDrawingUserRequest:
            detected_new_request = True

        self.cml_reader_synchronize(acquire=True)
        self.cml_reader_synchronize(acquire=False)
        self.cml_reader_synchronize(acquire=True)

        self.__step = self.simulation.getCurrentStep()

        for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
            graphics_frame = win.widget()

            if graphics_frame.is_screenshot_widget:
                continue

            ok_to_draw = self.simulation.data_ready
            if detected_new_request and self.pause_act.isEnabled():
                # new requests i.e. new field configuration or new projection
                # can only be drawn if simulation is paused otherwise we will get crash in
                # FielfExtractorCML.fillCellFieldData3D
                ok_to_draw = False

            if ok_to_draw:

                graphics_frame.draw(self.basicSimulationData)

            self.__updateStatusBar(self.__step)

        self.simulation.drawMutex.unlock()
        self.simulation.readFileSem.release()

        if self.newDrawingUserRequest:
            self.newDrawingUserRequest = False
            if self.pause_act.isEnabled():
                self.__pauseSim()

    def cml_reader_synchronize(self, acquire=True):
        """
        acquires or releases key synchromization primitives from CMLReader

        :param acquire:
        :return: None
        """
        if acquire:
            self.simulation.drawMutex.lock()
            self.simulation.readFileSem.acquire()
        else:
            self.simulation.drawMutex.unlock()
            self.simulation.readFileSem.release()


    def drawFieldRegular(self):
        """
        Draws field during "regular" simulation

        :return: None
        """
        if not self.simulationIsRunning:
            return

        if self.newDrawingUserRequest:
            self.newDrawingUserRequest = False
            if self.pause_act.isEnabled():
                self.__pauseSim()
        self.simulation.drawMutex.lock()

        start_completed_no_mcs = False
        if self.__step < 0:
            start_completed_no_mcs = True
        else:
            self.__step = self.simulation.getCurrentStep()

        if self.mysim:

            for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
                graphics_frame = win.widget()

                if graphics_frame.is_screenshot_widget:
                    continue

                graphics_frame.draw(self.basicSimulationData)

                # show MCS in lower-left GUI
                if start_completed_no_mcs:
                    self.__updateStatusBar('start')
                else:
                    self.__updateStatusBar(self.__step)

        self.simulation.drawMutex.unlock()

    def updateSimulationProperties(self):
        """
        Initializes basic simulation data - fieldDim, number of steps etc.

        :return: bool - flag indicating if initialization of basic simulation data was successful
        """

        if self.__viewManagerType == ViewManagerType.REGULAR:

            if not self.mysim:
                return

            sim_obj = self.mysim()
            if not sim_obj: return False

            field_dim = sim_obj.getPotts().getCellFieldG().getDim()

            if field_dim.x == self.fieldDim.x and field_dim.y == self.fieldDim.y and field_dim.z == self.fieldDim.z:
                return False

            self.fieldDim = field_dim
            self.basicSimulationData.fieldDim = self.fieldDim
            self.basicSimulationData.sim = sim_obj
            self.basicSimulationData.numberOfSteps = sim_obj.getNumSteps()

            return True

        elif self.__viewManagerType == ViewManagerType.REPLAY:
            if self.simulation.dimensionChange():
                self.simulation.resetDimensionChangeMonitoring()
                self.fieldDim = self.simulation.fieldDim
                self.basicSimulationData.fieldDim = self.fieldDim
                self.fieldExtractor.setFieldDim(self.basicSimulationData.fieldDim)
                return True

            return False

    def updateVisualization(self):
        """
        Updates visualization properties - called e.g. after resizing of the lattice

        :return: None
        """

        self.fieldStorage.allocateCellField(self.fieldDim)
        # this updates cross sections when dimensions change

        for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
            win.widget().update_cross_section(self.basicSimulationData)

        for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
            graphicsWidget = win.widget()
            # graphicsWidget.resetAllCameras()
            graphicsWidget.reset_all_cameras(self.basicSimulationData)

        # self.__drawField()

        if self.simulationIsRunning and not self.simulationIsStepping:
            self.__runSim()  # we are immediately restarting it after e.g. lattice resizing took place

    def _drawField(self):
        """
        Calls __drawField . Called from GraphicsFrameWidget.py

        :return: None
        """

        self.__drawField()

    def __drawField(self):
        """
        Dispatch function to draw simulation snapshots

        :return: None
        """

        # here we are resetting previous warnings because draw functions may write their own warning
        # self.displayWarning('')

        __drawFieldFcn = getattr(self, "drawField" + str(self.__viewManagerType))

        properties_updated = self.updateSimulationProperties()

        if properties_updated:
            # __drawFieldFcn() # this call is actually unnecessary
            # for some reason cameras have to be initialized after drawing resized lattice
            # and draw function has to be repeated
            self.updateVisualization()
        self.basicSimulationData.current_step = self.current_step
        __drawFieldFcn()

    def displayWarning(self, warning_text):
        """
        Displays Warnings in the status bar

        :param warning_text: str - warning text
        :return: None
        """
        self.warnings.setText(warning_text)

    def __updateStatusBar(self, step: Union[int, str]) -> None:
        """
        Updates status bar

        :param step:  - current MCS
        :return: None
        """

        display_units = Configuration.getSetting('DisplayUnits')
        time_unit, time_scaling_factor, length_unit, length_scaling_factor = CompuCellSetup.persistent_globals.conversion_factors

        if display_units and time_unit.strip() and time_scaling_factor>0.0:
            msg = f"{step*time_scaling_factor:.3g} {time_unit}"
        else:
            msg = f"MC Step: {step}"
        self.mcSteps.setText(msg)

    def displayStatusInfo(self, text):
        self.statusLabel.setText(text)

    def __pauseSim(self):
        """
        slot that pauses simulation

        :return: None
        """
        if self.__viewManagerType == ViewManagerType.REPLAY:
            self.cmlReplayManager.set_run_state(state=PAUSE_STATE)

        semaphore_unlocked = self.simulation.semPause.available()

        if semaphore_unlocked:
            self.simulation.semPause.acquire()
            self.run_act.setEnabled(True)
            self.pause_act.setEnabled(False)
            self.__drawField()

    def __save_windows_layout(self):
        """
        Saves windows layout in the _settings.xml

        :return: None
        """

        windows_layout = {}

        window_list_to_save_layout = list(
            self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL)) + list(
            self.win_inventory.getWindowsItems(STEERING_PANEL_LABEL))

        for key, win in list(self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL)):
            print('key, win = ', (key, win))
            widget = win.widget()
            # if not widget.allowSaveLayout: continue
            if widget.is_screenshot_widget:
                continue

            gwd = widget.get_graphics_window_data()

            # fill size and position of graphics windows data using mdiWidget,
            # NOT the internal widget such as GraphicsFrameWidget - sizes and positions are base on MID widet settings
            gwd.winPosition = win.pos()
            gwd.winSize = win.size()

            windows_layout[key] = gwd.toDict()

        # handling plot windows
        try:
            print(self.plotManager.plot_window_list)
        except AttributeError:
            print("plot manager does not have plotWindowList member")

        plot_layout_dict = self.plotManager.get_plot_windows_layout_dict()
        msg_window_layout_dict = self.popup_window_manager.get_popup_windows_layout_dict()

        # combining two layout dicts
        windows_layout_combined = windows_layout.copy()
        windows_layout_combined.update(plot_layout_dict)

        windows_layout_combined.update(msg_window_layout_dict)

        # handling steerling panel
        steering_panel_layout_dict = self.get_steering_panel_layout_dict()

        windows_layout_combined.update(steering_panel_layout_dict)

        Configuration.setSetting('WindowsLayout', windows_layout_combined)

    def get_steering_panel_layout_dict(self) -> dict:
        """
        returns a dictionary with steering panel(s) layout specs - used in saving/restoring layout

        :return:
        """

        windows_layout = {}

        for winId, win in self.win_inventory.getWindowsItems(STEERING_PANEL_LABEL):

            gwd = GraphicsWindowData()
            gwd.sceneName = 'Steering Panel'
            gwd.winType = 'steering_panel'
            gwd.winSize = win.size()
            gwd.winPosition = win.pos()

            windows_layout[gwd.sceneName] = gwd.toDict()

        return windows_layout

    def restore_steering_panel(self):
        """
        Restores layout of the steering panel

        :return: None
        """
        windows_layout_dict = Configuration.getSetting('WindowsLayout')

        if not windows_layout_dict:
            return

        for winId, win in self.win_inventory.getWindowsItems(STEERING_PANEL_LABEL):
            try:
                window_data_dict = windows_layout_dict['Steering Panel']
            except KeyError:
                continue

            gwd = GraphicsWindowData()
            gwd.fromDict(window_data_dict)

            if gwd.winType != 'steering_panel':
                return

            win.move(gwd.winPosition)
            win.resize(gwd.winSize)
            win.move(gwd.winPosition)

    def __simulationStop(self):
        """
        Slot that handles simulation stop

        :return: None
        """
        # Once user requests explicit stop of the simulation we stop regardless whether this is parameter scan or not.
        # To stop parameter scan we reset variables used to seer parameter scan to their default (non-param scan) values

        self.runAgainFlag = False

        # we do not save windows layout for simulation replay
        if self.__viewManagerType != ViewManagerType.REPLAY:
            self.__save_windows_layout()

        if self.__viewManagerType == ViewManagerType.REPLAY:
            self.cmlReplayManager.set_run_state(state=STOP_STATE)

            self.run_act.setEnabled(True)
            self.step_act.setEnabled(True)
            self.pause_act.setEnabled(False)
            self.stop_act.setEnabled(False)

            self.cmlReplayManager.initial_data_read.disconnect(self.initializeSimulationViewWidget)
            self.cmlReplayManager.subsequent_data_read.disconnect(self.handleCompletedStep)
            self.cmlReplayManager.final_data_read.disconnect(self.handleSimulationFinished)

        if not self.pause_act.isEnabled():
            self.__stopSim()
            self.__cleanAfterSimulation()
        else:
            self.simulation.setStopSimulation(True)

    # def __simulationSerialize(self):
    #     """
    #     Slot that handles request to serialize simulation
    #     :return:None
    #     """
    #     # print self.simulation.restartManager
    #     currentStep = self.simulation.sim.getStep()
    #     if self.pause_act.isEnabled():
    #         self.__pauseSim()
    #     self.simulation.restartManager.output_restart_files(currentStep, True)

    def restore_default_settings(self):
        """
        Replaces existing simulation's settings with the default ones

        :return: None
        """
        # works only for running simulation

        if not self.simulationIsRunning:
            return

        ret = QMessageBox.question(self, "Restoring Default Simulation Setting",
                                    "Need to stop existing simulation to restore default simulation settings. "
                                    "Do you want to proceed?",
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                                   )
        if ret == QMessageBox.StandardButton.No:
            return

        self.restore_default_settings_local_flag = True
        self.__stopSim()
        # Configuration.replace_custom_settings_with_defaults()

    def manage_simulation_settings(self):
        """
        Displays simulation settings management dialog.

        :return: None
        """
        manager = SimulationSettingsManager(
            parent=self,
            simulation_file_name=self.__sim_file_name,
            save_windows_layout=self.__save_windows_layout
        )
        manager.show_dialog()

    def export_settings_to_xml(self):
        """
        Kept for compatibility with older action wiring.

        :return: None
        """
        self.manage_simulation_settings()


    def restore_default_global_settings(self):
        """
        Removes global settings

        :return: None
        """

        if self.simulationIsRunning:
            ret = QMessageBox.question(self, "Restoring Global Simulation Setting",
                                       "Need to <b>stop</b> existing simulation and <b>close the Player</b>"
                                       " to restore default global settings. <br/>"
                                       "Do you want to proceed?",
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                                       )
            if ret == QMessageBox.StandardButton.No:
                return

            self.__stopSim()
        else:
            ret = QMessageBox.question(self, "Restoring Global Simulation Setting",
                                       "Need to <b>close the Player</b>"
                                       " to restore default global settings. <br/>"
                                       "Do you want to proceed?",
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                                       )
            if ret == QMessageBox.StandardButton.No:
                return



        Configuration.restore_default_global_settings()
        self.quit()

    def quit(self, error_code=0):
        """Quit the application."""
        print('error_code = ', error_code)
        QCoreApplication.instance().exit(error_code)
        print('AFTER QtCore.QCoreApplication.instance()')

    def __cleanAfterSimulation(self, _exitCode=0):
        """
        Cleans after simulation is done

        :param _exitCode: exit code from the simulation
        :return: None
        """
        pg = CompuCellSetup.persistent_globals
        self.reset_control_buttons_and_actions()
        self.reset_control_variables()

        # re-init (empty) the fieldTypes dict, otherwise get previous/bogus fields in graphics win field combobox
        self.fieldTypes = {}

        self.UI.save_ui_geometry()
        # self.__save_windows_layout()
        # saving settings with the simulation

        # Since we cache settings in memory for the duration of simulation, first thing we must do after the
        # simulation is over is to write memory content to the DB because at this point  on-disk db must
        # be storing the  updated settings
        Configuration.writeAllSettings()
        Configuration.initConfiguration()

        # we will be copying updated settings here
        pg.copy_custom_settings_to_output_folder()

        if self.customSettingPath:
            if self.restore_default_settings_local_flag:
                Configuration.replace_custom_settings_with_defaults()
            else:
                Configuration.load_or_create_simulation_settings(self.customSettingPath, self.customSettingPathXML)

            self.customSettingPath = ''
            self.customSettingPathXML = ''

        if Configuration.getSetting("ClosePlayerAfterSimulationDone") or self.closePlayerAfterSimulationDone:
            Configuration.setSetting("RecentFile", os.path.abspath(self.__sim_file_name))

            Configuration.setSetting("RecentSimulations", os.path.abspath(self.__sim_file_name))

            # sys.exit(_exitCode)


            CompuCellSetup.resetGlobals()
            self.quit()

        # in case there is pending simulation to be run we will put it a recent simulation
        # so that it can be ready to run without going through open file dialog
        if self.nextSimulation != "":
            Configuration.setSetting("RecentSimulations", self.nextSimulation)
            self.nextSimulation = ""

        self.simulation.sim = None
        self.basicSimulationData.sim = None
        self.mysim = None

        if self.screenshotManager:
            self.screenshotManager.cleanup()

        self.screenshotManager = None

        CompuCellSetup.resetGlobals()

        QTimer.singleShot(0, self.detect_compiled_steppables)

        # self.close_all_windows()

    def close_all_windows(self):
        """
        Closes all windows

        :return: None
        """
        for win in list(self.win_inventory.values()):
            try:
                if not sys.platform.startswith('win'):
                    win.showNormal()
            except:
                pass
            win.close()

        self.win_inventory.set_counter(0)

    def __stopSim(self):
        """
        stops simulation thread

        :return: None
        """
        # self.simulation.stop()
        self.stopRequestSignal.emit()
        self.simulation.wait()



    def makeCustomSimDir(self, _dirName, _simulationFileName):
        """
        Creates custom simulation output directory

        :param _dirName: str - custom directory name
        :param _simulationFileName: current simulation file name
        :return: tuple (custom directory name, base file name for directory)
        """
        fullFileName = os.path.abspath(_simulationFileName)
        (filePath, baseFileName) = os.path.split(fullFileName)
        baseFileNameForDirectory = baseFileName.replace('.', '_')
        if not os.path.isdir(_dirName):
            os.mkdir(_dirName)
            return (_dirName, baseFileNameForDirectory)
        else:
            return ("", "")

    # # Shows the plugin view tab
    # def showPluginView(self, pluginInfo):
    #     """
    #     Shows PLugin information - deprecated
    #     :param pluginInfo:plugin information
    #     :return:None
    #     """
    #     textStr = QString('<div style="margin: 10px 10px 10px 20px; font-size: 14px"><br />\
    #     Plugin: &nbsp; &nbsp; &nbsp; &nbsp; &nbsp; <b>%1</b><br />\
    #     Description: &nbsp; %2</div>').arg(pluginInfo[0]).arg(pluginInfo[1])
    #
    #     gip = DefaultData.getIconPath
    #     if self.pluginTab is None:
    #         self.pluginTab = QTextEdit(textStr, self)
    #         self.addTab(self.pluginTab, QIcon(gip("plugin.png")), pluginInfo[0])
    #         # self.closeTab.show()
    #     else:
    #         # The plugin view always has index 1 if simview present 0 otherwhise
    #         if self.count() == 2:
    #             idx = 1
    #         else:
    #             idx = 0
    #         self.setTabText(idx, pluginInfo[0])  # self.currentIndex()
    #         self.pluginTab.setText(textStr)
    #
    #     self.setCurrentIndex(1)

    def setInitialCrossSection(self, _basicSimulationData):
        """
        Initializes cross section bar for vtk graphics window

        :param _basicSimulationData: BasicSimulationData
        :return: None
        """
        for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
            graphicsFrame = win.widget()
            graphicsFrame.set_initial_cross_section(_basicSimulationData)

    def initGraphicsWidgetsFieldTypes(self):
        """
        Initializes graphics field types for vtk graphics window

        :return: None
        """
        for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
            graphicsFrame = win.widget()
            graphicsFrame.set_field_types_combo_box(self.fieldTypes)

    # Shows simulation view tab
    def showSimView(self, file):
        """
        Shows Initial simulation view. calls function to restore windows layout

        :param file: str - file path - unused
        :return: None
        """

        self.prepare_area_for_new_simulation()

        # Create self.mainGraphicsWindow
        self.__step = 0

        self.showDisplayWidgets()

        simObj = None
        if self.mysim:
            simObj = self.mysim()
            # if not simObj:return

        self.__fieldType = ("Cell_Field", FIELD_TYPES[0])

        if self.basicSimulationData.sim:
            cellField = simObj.getPotts().getCellFieldG()

            self.__drawField()

            # # Fields are available only after simulation is loaded
            self.setFieldTypes()
        else:

            self.__drawField()

            self.setFieldTypesCML()

        self.setInitialCrossSection(self.basicSimulationData)

        self.initGraphicsWidgetsFieldTypes()

        self.drawingAreaPrepared = True

        self.__restoreWindowsLayout()

    def __restoreWindowsLayout(self):
        """
        Restores windows layout based on the WindowsLayout setting.
        Known limitation - when extra field is specified outside steppable constructopr
        this window will NOT be restored. Instead it will default to cell field

        :return: None
        """

        windows_layout_dict = Configuration.getSetting('WindowsLayout')

        # first restore main window with id 0 - this window is the only window open at this point
        # and it is open by default when simulation is started
        # that's why we have to treat it in a special way but only when we determine
        # that windows_layout_dict is not empty

        if len(list(windows_layout_dict.keys())):
            try:
                # windowDataDict0 = windows_layout_dict[
                #     str(0)]  # inside windows_layout_dict windows are labeled using ints represented as strings
                try:
                    # inside windows_layout_dict windows are labeled using ints represented as strings
                    window_data_dict0 = windows_layout_dict[str(0)]
                except KeyError:
                    try:
                        window_data_dict0 = windows_layout_dict[0]
                    except KeyError:
                        raise KeyError('Could not find 0 in the keys of windows_layout_dict')

                gwd = GraphicsWindowData()

                gwd.fromDict(window_data_dict0)

                if gwd.winType == GRAPHICS_WINDOW_LABEL:
                    graphics_window = self.lastActiveRealWindow
                    gfw = graphics_window.widget()

                    # we are using move, resize, move pattern to deal with Windows inconsistencies when restoring
                    # proper size and position of graphics windows

                    graphics_window.move(gwd.winPosition)
                    graphics_window.resize(gwd.winSize)
                    graphics_window.move(gwd.winPosition)
                    gfw.apply_graphics_window_data(gwd)

            except KeyError:
                # in case there is no main window with id 0 in the settings we kill the main window

                graphics_window = self.lastActiveRealWindow
                graphics_window.close()

                pass

        # we make a sorted list of graphics windows. Graphics Window with lowest id assumes role of
        # mainGraphicsWindow (actually this should be called maingraphicsWidget)
        win_id_list = []
        for windowId, windowDataDict in windows_layout_dict.items():
            if windowId == 0 or windowId == '0':
                continue

            gwd = GraphicsWindowData()

            gwd.fromDict(windowDataDict)

            if gwd.winType != GRAPHICS_WINDOW_LABEL:
                continue
            try:
                win_id_list.append(int(windowId))
            except:
                pass

            win_id_list = sorted(win_id_list)

        # restore graphics windows first
        for win_id in win_id_list:
            try:
                windowDataDict = windows_layout_dict[win_id]
            except:

                windowDataDict = windows_layout_dict[win_id]

            gwd = GraphicsWindowData()

            gwd.fromDict(windowDataDict)

            if gwd.winType != GRAPHICS_WINDOW_LABEL:
                continue

            if gwd.sceneName not in list(self.fieldTypes.keys()):
                continue  # we only create window for a sceneNames (e.g. fieldNames) that exist in the simulation

            graphics_window = self.add_new_graphics_window()
            gfw = graphics_window.widget()

            graphics_window.move(gwd.winPosition)
            graphics_window.resize(gwd.winSize)
            graphics_window.move(gwd.winPosition)

            gfw.apply_graphics_window_data(gwd)

    def setFieldTypesCML(self):
        """
        initializes field types for VTK vidgets during vtk replay mode

        :return: None
        """

        # Add cell field
        self.fieldTypes["Cell_Field"] = FIELD_TYPES[0]  # "CellField"

        for fieldName in list(self.simulation.fieldsUsed.keys()):
            if fieldName != "Cell_Field":
                self.fieldTypes[fieldName] = self.simulation.fieldsUsed[fieldName]

    def setFieldTypes(self):
        """
        initializes field types for VTK widgets during regular simulation.
        Use this function to set up fields that you want to appear in
        GraphicsFrame/GraphicsFrameWidget Fields combo box

        :return: None
        """
        sim_obj = self.mysim()
        if not sim_obj:
            return

        extra_field_registry = CompuCellSetup.persistent_globals.field_registry

        # self.fieldTypes["Cell_Field"] = FIELD_TYPES[0]
        self.fieldTypes["Cell_Field"] = FieldProperties(field_name="Cell_Field", field_type=FIELD_TYPES[0],precision_type="uint8")

        conc_shared_numpy_field_name_vec_engine_owned = sim_obj.getConcentrationSharedNumpyFieldNameVectorEngineOwned()

        conc_field_name_vec = sim_obj.getConcentrationFieldNameVector()
        # putting concentration fields from simulator
        for fieldName in conc_field_name_vec:
            if fieldName not in conc_shared_numpy_field_name_vec_engine_owned:
                # self.fieldTypes[fieldName] = FIELD_TYPES[1]
                self.fieldTypes[fieldName] = FieldProperties(field_name=fieldName, field_type=FIELD_TYPES[1],precision_type="float32")

        # handling concentration shared numpy fields that are managed by c++
        for fieldName in conc_shared_numpy_field_name_vec_engine_owned:
            # initializing and registering engine-created (in CC3D C++ code) concentration field
            extra_field_registry.engine_scalar_field_to_field_adapter(fieldName)
            # fields added to fieldTypes are the fields that show up in the ComboBox
            # of the GraphicsFrame/GraphicsFrameWidget

            self.fieldTypes[fieldName] = FieldProperties(field_name=fieldName, field_type=FIELD_TYPES[1],
                                                         precision_type="float32")

        # handling generic concentration shared numpy fields (char, short, int, ...) that are managed by c++
        for fieldName in sim_obj.getGenericScalarFieldNameVectorEngineOwned():
            field_properties = extra_field_registry.engine_scalar_field_to_field_adapter_generic(fieldName)
            # fields added to fieldTypes are the fields that show up in the ComboBox
            # of the GraphicsFrame/GraphicsFrameWidget
            self.fieldTypes[fieldName] = field_properties

        for fieldName in sim_obj.getVectorFieldNameVectorEngineOwned():
            # initializing and registering engine-created (in CC3D C++ code) vector field
            extra_field_registry.engine_vector_field_to_field_adapter(fieldName)
            # fields added to fieldTypes are the fields that show up in the ComboBox
            # of the GraphicsFrame/GraphicsFrameWidget

            self.fieldTypes[fieldName] = FieldProperties(field_name=fieldName, field_type=FIELD_TYPES[4],
                        precision_type="float32")

        # inserting extra scalar fields managed from Python script
        field_dict = extra_field_registry.get_fields_to_create_dict()
        for field_name, field_adapter in field_dict.items():
            current = self.fieldTypes.get(field_name)

            if not isinstance(current, FieldProperties):
                self.fieldTypes[field_name] = FieldProperties(
                    field_name=field_name,
                    field_type=FIELD_NUMBER_TO_FIELD_TYPE_MAP[field_adapter.field_type],
                    precision_type="float32"
                )

        # converting all values of self.fieldTypes to have FieldProperties type
        for field_name, field_type in self.fieldTypes.items():
            if not isinstance(self.fieldTypes[field_name], FieldProperties):
                self.fieldTypes[field_name] = FieldProperties(field_name=field_name,
                                                              field_type=field_type, precision_type="float32")

    def showDisplayWidgets(self):
        """
        Displays initial snapthos widgets - called from showSimView

        :return: None
        """

        # This block of code simply checks to see if some plugins assoc'd with Vis are defined
        # todo 5 - rework this - remove parsing away from the player

        persistent_globals = CompuCellSetup.persistent_globals
        check_for_COM_plugin  = persistent_globals.player_type != PlayerType.REPLAY

        cc3d_xml_2_obj_converter = CompuCellSetup.persistent_globals.cc3d_xml_2_obj_converter
        if cc3d_xml_2_obj_converter is not None:
            self.pluginCOMDefined = False
            self.pluginFPPDefined = False

            self.root_element = cc3d_xml_2_obj_converter.root
            elms = self.root_element.getElements("Plugin")
            elm_list = XMLUtils.CC3DXMLListPy(elms)
            for elm in elm_list:
                plugin_name = elm.getAttribute("Name")
                if plugin_name == "FocalPointPlasticity":
                    self.pluginFPPDefined = True
                    self.pluginCOMDefined = True  # if FPP is defined, COM will (implicitly) be defined

                if plugin_name == "CenterOfMass":
                    self.pluginCOMDefined = True

            # If appropriate, disable/enable Vis menu options
            if not self.pluginFPPDefined:
                self.fpp_links_act.setEnabled(False)
                self.fpp_links_act.setChecked(False)
                Configuration.setSetting("FPPLinksOn", False)
            else:
                self.fpp_links_act.setEnabled(True)

            if check_for_COM_plugin and not self.pluginCOMDefined:
                self.cell_glyphs_act.setEnabled(False)
                self.cell_glyphs_act.setChecked(False)
                Configuration.setSetting("CellGlyphsOn", False)
            else:
                self.cell_glyphs_act.setEnabled(True)
        plugins = []
        visualizations = []
        if not self.pluginCOMDefined:
            plugins.append("COM")
            visualizations.append("Glyphs")
        if not self.pluginFPPDefined:
            plugins.append("FPP")
            visualizations.append("FPP Links")

        if len(plugins):
            warning = f"{', '.join(plugins)} Plugin(s) not defined - turning off {', '.join(visualizations)}"

            self.displayWarning(warning)

    def setParams(self):
        """
        Calls __paramsChanged. Used from outside SimpleTabView

        :return: None
        """
        self.__paramsChanged()

    def __paramsChanged(self):
        """
        Slot linked to configsChanged signal - called after we hit 'OK' button on configuration dialog
        Also called during run initialization

        :return: None
        """

        self.__updateScreen = Configuration.getSetting("ScreenUpdateFrequency")
        self.__imageOutput = Configuration.getSetting("ImageOutputOn")
        self.__shotFrequency = Configuration.getSetting("SaveImageFrequency")
        self.__latticeOutputFlag = Configuration.getSetting("LatticeOutputOn")
        self.__latticeOutputFrequency = Configuration.getSetting("SaveLatticeFrequency")
        self.__projectLocation = str(Configuration.getSetting("ProjectLocation"))
        self.__outputLocation = str(Configuration.getSetting("OutputLocation"))

        self.__outputDirectory = str(Configuration.getSetting("OutputLocation"))
        if Configuration.getSetting("OutputToProjectOn"):
            self.__outputDirectory = str(Configuration.getSetting("ProjectLocation"))

        # todo 5 - write code that create screenshot output if parameters are changed
        # we call setup logging after parameters in config dialog got updated . this function checks
        # if change in logging configuration is necessary
        self.setup_logging()
        if self.simulation:
            self.init_simulation_control_vars()

    def setZoomItems(self, zitems):
        """
        Deprecated - was used to set zoom items in the combo box. We do not use it any longer

        :param zitems: list of zoom items e.g. 25,50,100, 125 etc...
        :return: None
        """
        self.zitems = zitems

    def zoomIn(self):
        """
        Slot called after user presses Zoom In button

        :return: None
        """

        active_sub_window = self.activeSubWindow()

        if not active_sub_window:
            return

        if isinstance(active_sub_window.widget(), Graphics.GraphicsFrameWidget.GraphicsFrameWidget):
            active_sub_window.widget().zoom_in()

    def zoomOut(self):
        """
        Slot called after user presses Zoom Out button

        :return: None
        """

        active_sub_window = self.activeSubWindow()

        if not active_sub_window:
            return

        if isinstance(active_sub_window.widget(), Graphics.GraphicsFrameWidget.GraphicsFrameWidget):
            active_sub_window.widget().zoom_out()

    # # File name should be passed
    def takeShot(self):
        """
        slot that adds screenshot configuration

        :return: None
        """
        if self.screenshotManager is not None and self.lastActiveRealWindow is not None:
            graphics_widget = self.lastActiveRealWindow.widget()
            if self.threeDRB.isChecked():
                camera = graphics_widget.ren.GetActiveCamera()
                # print "CAMERA SETTINGS =",camera
                self.screenshotManager.add_3d_screenshot(self.__fieldType[0], self.__fieldType[1], camera)
            else:
                plane_position_tupple = graphics_widget.get_plane()
                self.screenshotManager.add_2d_screenshot(self.__fieldType[0], self.__fieldType[1],
                                                         plane_position_tupple[0], plane_position_tupple[1])

    def prepareSimulationView(self):
        """
        One of the initialization functions - prepares initial simulation view

        :return: None
        """

        if self.__sim_file_name != "":
            file = QFile(self.__sim_file_name)
            if file is not None:
                self.showSimView(file)

        self.drawingAreaPrepared = True
        # needed in case switching from one sim to another (e.g. 1st has FPP, 2nd doesn't)
        self.update_active_window_vis_flags()

    def set_title_window_from_sim_fname(self, widget, abs_sim_fname):
        """
        Sets window title based on current simulation full name

        :param widget: {QWidget}
        :param abs_sim_fname: {str} absolute simulation fname
        :return: None
        """
        title_to_display = join(basename(dirname(abs_sim_fname)), basename(abs_sim_fname))
        # handling extra display label - only when user passes it via command line option

        persistent_globals = CompuCellSetup.persistent_globals
        title_window_display_label = ''
        if persistent_globals.parameter_scan_iteration is not None:
            title_window_display_label = f' - iteration - {persistent_globals.parameter_scan_iteration}'

        widget.setWindowTitle(title_to_display + f" - CompuCell3D Player{title_window_display_label}")

    def __openLDSFile(self, fileName=None):
        """
        Opens Lattice Description File - for vtk replay mode

        :param fileName: str - .dml file name
        :return: None
        """

        filter_ext = "Lattice Description Summary file  (*.dml )"

        default_dir = self.__outputDirectory

        if not os.path.exists(default_dir):
            default_dir = os.getcwd()

        self.fileName_tuple = QFileDialog.getOpenFileName(
            self.ui,
            QApplication.translate('ViewManager', "Open Lattice Description Summary file"),
            default_dir,
            filter_ext
        )

        self.__sim_file_name = self.fileName_tuple[0]

        self.__sim_file_name = os.path.abspath(str(self.__sim_file_name))

        # setting text for main window (self.UI) title bar
        self.set_title_window_from_sim_fname(widget=self.UI, abs_sim_fname=self.__sim_file_name)

        Configuration.setSetting("ImageOutputOn", False)
        Configuration.setSetting("LatticeOutputOn", False)

    def open_recent_sim(self) -> None:
        """
        Slot - opens recent simulation

        :return: None
        """
        if self.simulationIsRunning:
            return

        action = self.sender()
        if isinstance(action, QAction):
            self.__sim_file_name = str(action.data())

        # # opening screenshot description file
        # self.open_implicit_screenshot_descr_file()

        # setting text for main window (self.UI) title bar
        self.set_title_window_from_sim_fname(widget=self.UI, abs_sim_fname=self.__sim_file_name)

        persistent_globals = CompuCellSetup.persistent_globals

        self.__sim_file_name = os.path.abspath(self.__sim_file_name)
        persistent_globals.simulation_file_name = os.path.abspath(self.__sim_file_name)

        Configuration.setSetting("RecentFile", self.__sim_file_name)
        #  each loaded simulation has to be passed to a function which updates list of recent files
        Configuration.setSetting("RecentSimulations", self.__sim_file_name)
        QTimer.singleShot(0, self.detect_compiled_steppables)

    def check_for_param_scan(self, sim_file_name: Union[str, Path]) -> bool:
        """
        Checks for parameter scan simulation

        :param sim_file_name:
        :return:
        """

        param_scan_specs_fname = Path().joinpath(
            *(Path(sim_file_name).parts[:-1] + ('Simulation', 'ParameterScanSpecs.json')))

        current_scan_parameters_fname = Path().joinpath(
            *(Path(sim_file_name).parts[:-2] + ('current_scan_parameters.json',)))

        # if we find Simulation/ParameterScanSpecs.json but NOT current_scan_parameters.json then
        # we are dealing with launching parameter scan. If current_scan_parameters.json then we run it
        # as usual simulation and skip param scan launching step
        param_scan_flag = param_scan_specs_fname.exists() and not current_scan_parameters_fname.exists()

        return param_scan_flag

    def __openSimDialog(self):
        """
        This function is called when open file is triggered.
        Displays File open dialog to open new simulation

        :return: None
        """

        # set the cwd of the dialog based on the following search criteria:
        #     1: Directory of currently active editor
        #     2: Directory of currently active project
        #     3: CWD

        path_filter = "CompuCell3D simulation (*.cc3d *.xml *.py *.zip)"  # self._getOpenFileFilter()

        default_dir = str(Configuration.getSetting('ProjectLocation'))

        if not os.path.exists(default_dir):
            default_dir = os.getcwd()

        current_sim_file_name = self.__sim_file_name

        self.__sim_file_name = QFileDialog.getOpenFileName(self.ui,
                                                           QApplication.translate('ViewManager',
                                                                                  "Open Simulation File"),
                                                           default_dir,
                                                           path_filter
                                                           )

        # getOpenFilename may return tuple
        if isinstance(self.__sim_file_name, tuple):
            self.__sim_file_name = self.__sim_file_name[0]

        if not self.__sim_file_name:
            # if user clicks "Cancel" we keep existing simulation
            self.__sim_file_name = current_sim_file_name

        self.__sim_file_name = os.path.abspath(str(self.__sim_file_name))

        print('Selected simulation file:', self.__sim_file_name)
        self.openSim(self.__sim_file_name)

    def openSim(self, fileName=None):
        print('Opening simulation file:', fileName)

        self.__sim_file_name = fileName

        sim_extension = os.path.splitext(self.__sim_file_name)[1].lower()
        if sim_extension not in ['.cc3d', '.dml', '.zip']:
            print('Not a .cc3d of .dml file. Ignoring ')
            self.__sim_file_name = ''
            return

        if sim_extension in ['.zip']:
            unzipper = Unzipper(ui=self)
            self.__sim_file_name = unzipper.unzip_project(Path(self.__sim_file_name))

        # this happens when e.g. during unzipping of cc3d project we could not identify uniquely
        # a file or if we skip opening altogether
        if self.__sim_file_name is None or str(self.__sim_file_name) == '':
            return

        # setting text for main window (self.UI) title bar
        self.set_title_window_from_sim_fname(widget=self.UI, abs_sim_fname=self.__sim_file_name)

        CompuCellSetup.persistent_globals.simulation_file_name = self.__sim_file_name

        # Add the current opening file to recent files and recent simulation
        Configuration.setSetting("RecentFile", self.__sim_file_name)

        # each loaded simulation has to be passed to a function which updates list of recent files
        Configuration.setSetting("RecentSimulations", self.__sim_file_name)
        QTimer.singleShot(0, self.detect_compiled_steppables)

    def __checkCells(self, checked):
        """
        Slot that triggers display of cells

        :param checked: bool - flag determines if action is on or off
        :return: None
        """

        # Should be disabled when the simulation is not loaded!
        self.simulation.drawMutex.lock()
        self.update_active_window_vis_flags()
        if self.cells_act.isEnabled():
            Configuration.setSetting('CellsOn', checked)

            # MDIFIX
            for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
                graphicsWidget = win.widget()

                graphicsWidget.draw(basic_simulation_data=self.basicSimulationData)

                self.update_active_window_vis_flags(graphicsWidget)

        self.simulation.drawMutex.unlock()

    def __checkBorder(self, checked):
        """
        Slot that triggers display of borders

        :param checked: bool - flag determines if action is on or off
        :return: None
        """
        # Should be disabled when the simulation is not loaded!
        self.simulation.drawMutex.lock()
        self.update_active_window_vis_flags()

        if self.border_act.isEnabled():
            Configuration.setSetting('CellBordersOn', checked)

            for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
                graphicsWidget = win.widget()

                graphicsWidget.draw(basic_simulation_data=self.basicSimulationData)

                self.update_active_window_vis_flags(graphicsWidget)

        self.simulation.drawMutex.unlock()

    def __checkClusterBorder(self, checked):
        """
        Slot that triggers display of cluster borders

        :param checked: bool - flag determines if action is on or off
        :return: None
        """
        # Should be disabled when the simulation is not loaded!
        self.simulation.drawMutex.lock()

        self.update_active_window_vis_flags()
        if self.cluster_border_act.isEnabled():
            Configuration.setSetting('ClusterBordersOn', checked)

            # MDIFIX
            for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
                graphicsWidget = win.widget()
                graphicsWidget.draw(basic_simulation_data=self.basicSimulationData)
                self.update_active_window_vis_flags(graphicsWidget)

        self.simulation.drawMutex.unlock()

    def __checkCellGlyphs(self, checked):
        """
        Slot that triggers display of cell glyphs

        :param checked: bool - flag determines if action is on or off
        :return: None
        """
        # Should be disabled when the simulation is not loaded!
        self.simulation.drawMutex.lock()
        self.update_active_window_vis_flags()

        persistent_globals = CompuCellSetup.persistent_globals
        check_for_COM_plugin  = persistent_globals.player_type != PlayerType.REPLAY

        if self.cell_glyphs_act.isEnabled():
            if check_for_COM_plugin and not self.pluginCOMDefined:
                QMessageBox.warning(self, "Message",
                                    "Warning: You have not defined a CenterOfMass plugin",
                                    QMessageBox.StandardButton.Ok)
                self.cell_glyphs_act.setChecked(False)
                Configuration.setSetting("CellGlyphsOn", False)

                self.simulation.drawMutex.unlock()
                return

            # MDIFIX
            for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
                graphicsWidget = win.widget()
                graphicsWidget.draw(basic_simulation_data=self.basicSimulationData)

                self.update_active_window_vis_flags(graphicsWidget)

        self.simulation.drawMutex.unlock()

    def __checkFPPLinks(self, checked):
        """
        Slot that triggers display of FPP links

        :param checked: bool - flag determines if action is on or off
        :return: None
        """

        Configuration.setSetting("FPPLinksOn", checked)
        # Should be disabled when the simulation is not loaded!
        self.simulation.drawMutex.lock()
        self.update_active_window_vis_flags()

        if self.fpp_links_act.isEnabled():

            if not self.pluginFPPDefined:
                QMessageBox.warning(self, "Message",
                                    "Warning: You have not defined a FocalPointPlasticity plugin",
                                    QMessageBox.StandardButton.Ok)
                self.fpp_links_act.setChecked(False)
                Configuration.setSetting("FPPLinksOn", False)

                self.simulation.drawMutex.unlock()
                return

            # MDIFIX
            for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
                graphicsWidget = win.widget()
                graphicsWidget.draw(basic_simulation_data=self.basicSimulationData)
                self.update_active_window_vis_flags(graphicsWidget)

        self.simulation.drawMutex.unlock()

    def __checkFPPLinksColor(self, checked):
        """
        Slot that triggers display of colored FPP links

        :param checked: bool - flag determines if action is on or off
        :return: None
        """
        if checked and self.fpp_links_act.isChecked():
            self.fpp_links_act.setChecked(False)
            self.__checkFPPLinks(False)
        # if self.mainGraphicsWindow is not None:
        #                self.mainGraphicsWindow.hideFPPLinks()

        Configuration.setSetting("FPPLinksColorOn", checked)
        # Should be disabled when the simulation is not loaded!
        self.simulation.drawMutex.lock()
        self.update_active_window_vis_flags()

        if self.FPPLinksColorAct.isEnabled():

            # if self.lastActiveWindow is not None:
            # MDIFIX
            if self.lastActiveRealWindow is not None:
                # Check for FPP plugin - improve to not even allow glyphs if no CoM
                if not self.pluginFPPDefined:
                    QMessageBox.warning(self, "Message",
                                        "Warning: You have not defined a FocalPointPlasticity plugin",
                                        QMessageBox.StandardButton.Ok)
                    self.FPPLinksColorAct.setChecked(False)
                    Configuration.setSetting("FPPLinksColorOn", False)

                    self.simulation.drawMutex.unlock()
                    return

            for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
                graphicsWidget = win.widget()
                try:
                    if checked:
                        graphicsWidget.showFPPLinksColor()
                        self.FPPLinksColorAct.setChecked(True)
                        win.activateWindow()
                    else:
                        graphicsWidget.hideFPPLinksColor()
                        self.FPPLinksColorAct.setChecked(False)
                        win.activateWindow()

                except AttributeError as e:
                    pass

                self.update_active_window_vis_flags(graphicsWidget)

        self.simulation.drawMutex.unlock()

    def __checkContour(self, checked):
        """
        Slot that triggers display of contours - may be deprecated

        :param checked: bool - flag determines if action is on or off
        :return: None
        """
        if self.contourAct.isEnabled():

            # MDIFIX
            for winId, win in self.win_inventory.getWindowsItems(GRAPHICS_WINDOW_LABEL):
                graphicsWidget = win.widget()
                try:
                    if checked:
                        graphicsWidget.showContours(True)
                        self.contourAct.setChecked(True)
                        win.activateWindow()
                    else:
                        graphicsWidget.showContours(False)
                        self.contourAct.setChecked(False)
                        win.activateWindow()

                except AttributeError as e:
                    pass

                self.update_active_window_vis_flags(graphicsWidget)

    def __checkLimits(self, checked):
        """
        Placeholder function for concentration limits on/off - to be implemented

        :param checked:bool - flag determines if action is on or off
        :return: None
        """
        pass

    def __resetCamera(self):
        """
        Resets Camera for the current window

        :return: None
        """
        # print 'INSIDE RESET CAMERA'
        activeSubWindow = self.activeSubWindow()
        # print 'activeSubWindow=', activeSubWindow
        if not activeSubWindow:
            return

        if isinstance(activeSubWindow.widget(), Graphics.GraphicsFrameWidget.GraphicsFrameWidget):
            activeSubWindow.widget().reset_camera()

    def __checkCC3DOutput(self, checked):
        """
        Slot that triggers display output information in the console -may not work properly without QT
        linked to the core cc3d code

        :param checked: bool - flag determines if action is on or off
        :return: None
        """
        Configuration.setSetting("CC3DOutputOn", checked)

    def __showConfigDialog(self, pageName=None):
        """
        Private slot to set the configurations.

        :param pageName: name of the configuration page to show (string or QString)
        :return: None
        """
        active_field_names_list = []
        for idx in range(len(self.fieldTypes)):
            field_name = list(self.fieldTypes.keys())[idx]
            if field_name != 'Cell_Field':
                active_field_names_list.append(str(field_name))

        if self.lastActiveRealWindow is not None:
            try:
                currently_active_field = self.lastActiveRealWindow.widget().field_combo_box.currentText()
            except AttributeError:
                currently_active_field = ''

            if currently_active_field in active_field_names_list:
                active_field_names_list = list(
                    filter(lambda elem: elem != currently_active_field, active_field_names_list))
                active_field_names_list.insert(0, currently_active_field)

        Configuration.setUsedFieldNames(active_field_names_list)

        dlg = ConfigurationDialog(self, 'Configuration', True)
        self.dlg = dlg  # rwh: to allow enable/disable widgets in Preferences

        if len(self.fieldTypes) < 2:
            self.dlg.tab_field.setEnabled(False)
        else:
            self.dlg.tab_field.setEnabled(True)

        self.dlg.fieldComboBox.clear()

        for field_name in active_field_names_list:
            self.dlg.fieldComboBox.addItem(field_name)  # this is where we set the combobox of field names in Prefs

        allThemeNames = get_theme_names()
        if not Configuration.check_if_setting_exists("ThemeName"):
            Configuration.setSetting("ThemeName", "DefaultTheme")
        savedTheme = Configuration.getSetting("ThemeName")
        
        for i, themeName in enumerate(allThemeNames):
            self.dlg.themeComboBox.addItem(themeName)
            if themeName == savedTheme:
                self.dlg.themeComboBox.setCurrentIndex(i)
        self.dlg.enableThemeChanges()
                

        # TODO - fix this - figure out if config dialog has configsChanged signal
        # self.connect(dlg, SIGNAL('configsChanged'), self.__configsChanged)
        # dlg.configsChanged.connect(self.__configsChanged)

        dlg.show()

        dlg.exec()
        QApplication.processEvents()

        if dlg.result() == QDialog.DialogCode.Accepted:
            # Saves changes from all configuration pages!
            #            dlg.setPreferences()
            Configuration.syncPreferences()
            self.trigger_configs_changed()  # Explicitly calling signal 'configsChanged'
            # updating pauseAt
            pg = CompuCellSetup.persistent_globals
            pg.pause_at = str_to_int_container(s=Configuration.getSetting("PauseAt"), container='dict')
            if self.simulationIsRunning or self.simulationIsStepping:
                self.redo_completed_step()

    def __generatePIFFromCurrentSnapshot(self):
        """
        Slot that generates PIFF file from current snapshot - calls either __generatePIFFromVTK or
        __generatePIFFromRunningSimulation depending on th4e running mode

        :return: None
        """
        if self.__viewManagerType == ViewManagerType.REPLAY:
            self.__generatePIFFromVTK()
        else:
            self.__generatePIFFromRunningSimulation()

    def __generatePIFFromRunningSimulation(self):
        """

        :return: None
        """
        if self.pause_act.isEnabled():
            self.__pauseSim()

        full_sim_file_name = os.path.abspath(self.__sim_file_name)
        sim_file_path = os.path.dirname(full_sim_file_name)

        filter = "Choose PIF File Name (*.piff *.txt )"  # self._getOpenFileFilter()
        pif_file_name_selection = QFileDialog.getSaveFileName(
            self.ui,
            QApplication.translate('ViewManager', "Save PIF File As ..."),
            sim_file_path,
            filter
        )

        # todo - have to recode C++ code to take unicode as filename...
        pifFileName = str(pif_file_name_selection[0])
        self.simulation.generatePIFFromRunningSimulation(pifFileName)

    def __generatePIFFromVTK(self):
        """
        Slot that generates PIFF file from current vtk replay snapshot - calls __generatePIFFromVTK

        :return: None
        """

        if self.pause_act.isEnabled():
            self.__pauseSim()

        full_sim_file_name = os.path.abspath(self.__sim_file_name)
        sim_file_path = os.path.dirname(full_sim_file_name)

        filter = "Choose PIF File Name (*.piff *.txt )"  # self._getOpenFileFilter()
        pif_file_name_selection = QFileDialog.getSaveFileName(
            self.ui,
            QApplication.translate('ViewManager', "Save PIF File As ..."),
            sim_file_path,
            filter
        )

        # todo - have to recode C++ code to take unicode as filename...
        pif_file_name = str(pif_file_name_selection[0])
        self.simulation.generate_pif_from_vtk(self.simulation.currentFileName, pif_file_name)


    def generate_restart_snapshot(self) -> None:
        """
        Generated on-demand restart snapshot

        :return: None
        """

        pg = CompuCellSetup.persistent_globals
        out_dir = pg.output_directory

        full_sim_file_name = os.path.abspath(self.__sim_file_name)
        if out_dir is None:
            out_dir = os.path.dirname(full_sim_file_name)

        if self.pause_act.isEnabled():
            self.__pauseSim()

        # todo - leaving it in case we decide to allow custom output directories
        # restart_dir_selection = QFileDialog.getExistingDirectory(
        #     self.ui,
        #     QApplication.translate('ViewManager', "Restart Snapshot Directory ..."),
        #     out_dir
        # )
        #
        # if restart_dir_selection.strip() == '':
        #     return

        restart_manager = pg.restart_manager

        if restart_manager is None:
            return

        restart_manager.output_restart_files(step=pg.simulator.getStep(), on_demand=True)

    def open_screenshot_description_browser(self):
        """
        Opens up a screenshot description browser widget

        :return: None
        """
        self.screenshot_desc_browser = ScreenshotDescriptionBrowser(parent=self)
        self.screenshot_desc_browser.load()
        if self.screenshot_desc_browser.exec():
            print('Screenshots shown')

        print('opening scr browser')

    def generate_simulation_movies(self):

        dlg = MovieGeneratorDialog(self)
        dlg.exec()
    # def generate_simulation_movies(self):
    #     pass

    def trigger_configs_changed(self):
        """
        Private slot to handle a change of the preferences. Called after we hit Ok builtin on configuration dialog

        :return: None
        """
        self.configsChanged.emit()

    def redo_completed_step(self):
        """
        requests redo of the completed step

        :return: None
        """

        self.redoCompletedStepSignal.emit()

    def setModelEditor(self, modelEditor):
        """
        assigns model editor to a local variable - called from UserInterface.py

        :param modelEditor: model editor
        :return: None
        """
        self.__modelEditor = modelEditor

    def __createStatusBar(self):
        """
        Creates Status bar layout

        :return: None
        """

        self.__statusBar = self.UI.statusBar()
        self.mcSteps = QLabel()
        self.mcSteps.setStyleSheet("QLabel { color : red; }")

        self.warnings = QLabel()
        self.warnings.setStyleSheet("QLabel { color : red; }")

        self.statusLabel = QLabel()
        self.setupStatusLabelSubscribers()

        self.__statusBar.addWidget(self.mcSteps)
        self.__statusBar.addWidget(self.warnings)
        self.__statusBar.addWidget(self.statusLabel)

    def setupStatusLabelSubscribers(self):
        setupMovieStatusHandler(self.displayStatusInfo)
