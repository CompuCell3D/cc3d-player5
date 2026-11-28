# todo: abstract launch buttons to installed editors

import sys
import json
from weakref import ref
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
import cc3d.player5.Configuration as Configuration
from cc3d.player5 import DefaultData
import cc3d
import datetime
from cc3d.player5.Plugins.ViewManagerPlugins.DemoBrowser import DemoBrowser
from cc3d.player5.Utilities.WebFetcher import WebFetcher
from cc3d.player5.Utilities import update_cc3d
from os import environ
import shlex
import subprocess
from cc3d.player5.Utilities.terminal import Terminal


try:
    from cc3d.player5.Utilities.WebFetcherRequests import WebFetcherRequests

    requests_web_fetcher_available = True
except ImportError:
    requests_web_fetcher_available = False

gip = DefaultData.getIconPath

MODULENAME = '------- SimpleViewManager: '


class SimpleViewManager(QObject):

    def __init__(self, ui):
        QObject.__init__(self)
        self.visual = {
            "CellsOn": Configuration.getSetting("CellsOn"),
            "CellBordersOn": Configuration.getSetting("CellBordersOn"),
            "ClusterBordersOn": Configuration.getSetting("ClusterBordersOn"),
            "CellGlyphsOn": Configuration.getSetting("CellGlyphsOn"),
            "FPPLinksOn": Configuration.getSetting("FPPLinksOn"),
            "CC3DOutputOn": Configuration.getSetting("CC3DOutputOn"),
            "ConcentrationLimitsOn": Configuration.getSetting("ConcentrationLimitsOn"),
            "ZoomFactor": Configuration.getSetting("ZoomFactor"),
        }

        self.cc3d_updates_url = \
            "https://github.com/CompuCell3D/CompuCell3D/releases/latest/download/cc3d-release.json"

        # file actions
        self.open_act = None
        self.open_lds_act = None
        self.demo_menu_act = None
        self.exit_act = None
        self.twedit_act = None

        # Simulation actions
        self.run_act = None
        self.step_act = None
        self.pause_act = None
        self.stop_act = None
        self.restore_default_settings_act = None
        self.restore_default_global_settings_act = None

        # visualization actions
        self.cells_act = None
        self.border_act = None
        self.cluster_border_act = None
        self.cell_glyphs_act = None
        self.fpp_links_act = None
        self.limits_act = None
        self.cc3d_output_on_act = None
        self.reset_camera_act = None
        self.zoom_in_act = None
        self.zoom_out_act = None

        # tools Actions
        self.config_act = None
        self.pif_from_vtk_act = None
        self.pif_from_simulation_act = None
        self.restart_snapshot_from_simulation_act = None
        self.manage_custom_settings_act = None
        self.screenshot_description_browser_act = None
        self.movie_generator_act = None

        # windows actions
        self.new_graphics_window_act = None
        self.tile_act = None
        self.cascade_act = None
        self.minimize_all_graphics_windows_act = None
        self.restore_all_graphics_windows_act = None
        self.close_active_window_act = None

        # help actions
        self.quick_act = None
        self.tutor_act = None
        self.ref_man_act = None
        self.about_act = None
        self.check_update_act = None
        self.whats_this_act = None

        self.display_no_update_info = False

        self.version_fetcher = None

        self.init_actions()
        self.ui = ui

    @property
    def ui(self):
        """
        Parent UserInterface instance

        :return: parent
        :rtype: cc3d.player5.UI.UserInterface.UserInterface
        """
        return self._ui()

    @ui.setter
    def ui(self, _ui):
        self._ui = ref(_ui)

    def init_file_menu(self):
        """
        Initializes file menu
        :return:
        """
        menu = QMenu(QApplication.translate('ViewManager', '&File'), self.ui)
        menu.addAction(self.open_act)

        # LDS lattice description summary  - xml file that specifies what simulation data has been written to the disk
        menu.addAction(self.open_lds_act)
        menu.addSeparator()
        menu.addAction(self.twedit_act)
        menu.addSeparator()
        recent_simulations_menu = menu.addMenu("Recent Simulations...")
        menu.addAction(self.demo_menu_act)
        menu.addSeparator()
        menu.addAction(self.exit_act)

        return menu, recent_simulations_menu

    def init_sim_menu(self):
        """
        Initializes simulation menu

        :return:
        """
        menu = QMenu(QApplication.translate('ViewManager', '&Simulation'), self.ui)
        menu.addAction(self.run_act)
        menu.addAction(self.step_act)
        menu.addAction(self.pause_act)
        menu.addAction(self.stop_act)

        menu.addSeparator()
        # --------------------
        menu.addAction(self.restore_default_settings_act)
        menu.addAction(self.restore_default_global_settings_act)

        return menu

    def init_visual_menu(self):
        """
        Initializes Visualization menu
        :return:
        """
        menu = QMenu(QApplication.translate('ViewManager', '&Visualization'), self.ui)
        menu.addAction(self.cells_act)
        menu.addAction(self.border_act)
        menu.addAction(self.cluster_border_act)
        menu.addAction(self.cell_glyphs_act)
        menu.addAction(self.fpp_links_act)
        menu.addAction(self.limits_act)
        menu.addSeparator()
        menu.addAction(self.cc3d_output_on_act)
        menu.addSeparator()
        menu.addAction(self.reset_camera_act)
        menu.addAction(self.zoom_in_act)
        menu.addAction(self.zoom_out_act)

        return menu

    def init_tools_menu(self):
        """
        Initializes Tools menu
        :return:
        """
        menu = QMenu(QApplication.translate('ViewManager', '&Tools'), self.ui)
        menu.addSeparator()
        menu.addAction(self.config_act)
        menu.addAction(self.manage_custom_settings_act)
        self.manage_custom_settings_act.setEnabled(False)

        menu.addAction(self.pif_from_simulation_act)
        self.pif_from_simulation_act.setEnabled(False)

        menu.addAction(self.pif_from_vtk_act)
        self.pif_from_vtk_act.setEnabled(False)

        menu.addAction(self.restart_snapshot_from_simulation_act)
        self.restart_snapshot_from_simulation_act.setEnabled(False)

        menu.addAction(self.screenshot_description_browser_act)
        self.screenshot_description_browser_act.setEnabled(True)

        menu.addAction(self.movie_generator_act)
        self.movie_generator_act.setEnabled(True)

        return menu

    def init_window_menu(self):
        """
        Imiplements Windows Menu
        :return:
        """
        menu = QMenu(QApplication.translate('ViewManager', '&Window'), self.ui)
        menu.menuAction().setMenuRole(QAction.MenuRole.NoRole)
        menu.addAction(self.new_graphics_window_act)
        menu.addAction(self.tile_act)
        menu.addAction(self.cascade_act)
        if getattr(self, 'MDI_ON', False):
            menu.addAction(self.minimize_all_graphics_windows_act)
            menu.addAction(self.restore_all_graphics_windows_act)
        menu.addSeparator()
        menu.addAction(self.close_active_window_act)

        # NOTE initialization of the menu is done in the updateWindowMenu function in SimpleTabView

        return menu

    def init_help_menu(self):
        """
        Implements Help Menu
        :return:
        """

        menu = QMenu(QApplication.translate('ViewManager', '&Help'), self.ui)
        menu.addAction(self.quick_act)
        menu.addAction(self.tutor_act)
        menu.addAction(self.ref_man_act)
        menu.addSeparator()
        menu.addSeparator()
        menu.addAction(self.check_update_act)
        menu.addSeparator()
        menu.addAction(self.about_act)
        menu.addSeparator()
        menu.addAction(self.whats_this_act)

        return menu

    def init_file_toolbar(self):
        """
        Initializes file toolbar
        :return:
        """
        tb = QToolBar(QApplication.translate('ViewManager', 'File'), self.ui)
        # UI.Config.ToolBarIconSize
        tb.setIconSize(QSize(20, 18))
        tb.setObjectName("FileToolbar")
        tb.setToolTip(QApplication.translate('ViewManager', 'File'))

        tb.addAction(self.open_act)
        tb.addAction(self.config_act)
        tb.addAction(self.twedit_act)
        tb.addAction(self.movie_generator_act)
        tb.addAction(self.manage_custom_settings_act)
        tb.addAction(self.compiled_steppables_act)

        return tb

    def init_visualization_toolbar(self):
        """
        Initializes Visualization toolbar
        :return:
        """
        tb = QToolBar(QApplication.translate('Visualization', 'Visualization'), self.ui)
        # UI.Config.ToolBarIconSize
        tb.setIconSize(QSize(20, 18))
        tb.setObjectName("VisualizationToolbar")
        tb.setToolTip(QApplication.translate('ViewManager', 'Visualization'))

        tb.addAction(self.zoom_in_act)
        tb.addAction(self.zoom_out_act)

        return tb

    def init_sim_toolbar(self):
        """
        Initializes Simulation toolbat
        :return:
        """
        tb = QToolBar(QApplication.translate('ViewManager', 'Simulation'), self.ui)
        # UI.Config.ToolBarIconSize
        tb.setIconSize(QSize(20, 18))
        tb.setObjectName("SimToolbar")
        tb.setToolTip(QApplication.translate('ViewManager', 'Simulation'))

        tb.addAction(self.run_act)
        tb.addAction(self.step_act)
        tb.addAction(self.pause_act)
        tb.addAction(self.stop_act)

        return tb

    def init_window_toolbar(self):
        """
        Initializes Window toolbar
        :return:
        """
        wtb = QToolBar(QApplication.translate('ViewManager', 'Window'), self.ui)
        # UI.Config.ToolBarIconSize
        wtb.setIconSize(QSize(20, 18))
        wtb.setObjectName("WindowToolbar")
        wtb.setToolTip(QApplication.translate('ViewManager', 'Window'))

        wtb.addAction(self.new_graphics_window_act)

        return wtb

    def init_actions(self):
        """
        Initializes actions
        :return:
        """
        # list containing all file actions

        self.init_window_actions()
        self.init_file_actions()
        self.init_sim_actions()
        self.init_visual_actions()
        self.init_tools_actions()
        self.init_help_actions()

    def init_file_actions(self):
        """
        This function does the following:

        - Create Action -- act = QAction()
        - Set status tip -- act.setStatusTip()
        - Set what's this -- act.setWhatsThis()
        - Connect signals -- self.connect(act, ...)
        - Add to the action list - actList.append(act)

        :return:
        """

        self.open_act = QAction(QIcon(gip("fileopen.png")), "&Open Simulation File (.cc3d)", self)
        self.open_act.setShortcut(QKeySequence("Ctrl+O"))

        self.open_lds_act = QAction(QIcon(gip("screenshots_open.png")), "&Open Lattice Description Summary File...",
                                    self)

        self.exit_act = QAction(QIcon(gip("exit2.png")), "&Exit", self)

        self.twedit_act = QAction(QIcon(gip("twedit-icon.png")), "Start Twe&dit++", self)

    def init_sim_actions(self):
        """
        initializes Simulaiton actions
        :return:
        """

        get_icon_path = DefaultData.getIconPath

        self.run_act = QAction(QIcon(get_icon_path("play.png")), "&Run", self)
        self.run_act.setShortcut(QKeySequence("Ctrl+M"))
        self.step_act = QAction(QIcon(get_icon_path("step.png")), "&Step", self)
        self.step_act.setShortcut(QKeySequence("Ctrl+E"))
        self.pause_act = QAction(QIcon(get_icon_path("pause.png")), "&Pause", self)
        self.pause_act.setShortcut(QKeySequence("Ctrl+D"))
        self.stop_act = QAction(QIcon(get_icon_path("stop.png")), "&Stop", self)
        self.stop_act.setShortcut(QKeySequence("Ctrl+X"))

        self.restore_default_settings_act = QAction("Restore Default Settings For Current Project", self)
        self.restore_default_global_settings_act = QAction("Restore Default Global Settings", self)

    def init_visual_actions(self):
        """
        Initializes Visualization actions
        :return:
        """
        self.cells_act = QAction("&Cells", self)
        self.cells_act.setCheckable(True)
        self.cells_act.setChecked(self.visual["CellsOn"])

        self.border_act = QAction("Cell &Borders", self)
        self.border_act.setCheckable(True)
        self.border_act.setChecked(self.visual["CellBordersOn"])

        self.cluster_border_act = QAction("Cluster Borders", self)
        self.cluster_border_act.setCheckable(True)
        self.cluster_border_act.setChecked(self.visual["ClusterBordersOn"])

        self.cell_glyphs_act = QAction("Cell &Glyphs", self)
        self.cell_glyphs_act.setCheckable(True)
        self.cell_glyphs_act.setChecked(self.visual["CellGlyphsOn"])

        # callbacks for these menu items in child class SimpleTabView
        self.fpp_links_act = QAction("&FPP Links", self)
        self.fpp_links_act.setCheckable(True)
        self.fpp_links_act.setChecked(self.visual["FPPLinksOn"])

        self.limits_act = QAction("Concentration &Limits", self)
        self.limits_act.setCheckable(True)
        self.limits_act.setChecked(self.visual["ConcentrationLimitsOn"])

        self.cc3d_output_on_act = QAction("&Turn On CompuCell3D Output", self)
        self.cc3d_output_on_act.setCheckable(True)
        self.cc3d_output_on_act.setChecked(self.visual["CC3DOutputOn"])

        self.reset_camera_act = QAction("Reset Camera for Graphics Window ('r')", self)

        self.zoom_in_act = QAction(QIcon(gip("zoomIn.png")), "&Zoom In", self)
        self.zoom_in_act.setShortcut(QKeySequence("Ctrl+Y"))
        self.zoom_out_act = QAction(QIcon(gip("zoomOut.png")), "&Zoom Out", self)

    def init_tools_actions(self):
        """
        initializes tools actions
        :return:
        """
        self.config_act = QAction(QIcon(gip("config.png")), "&Configuration...", self)

        self.config_act.setShortcut(QKeySequence("Ctrl+,"))

        self.config_act.setWhatsThis(
            """<b>Configuration</b>"""
            """<p>Set the configuration items of the simulation"""
            """ with your prefered values.</p>"""
        )

        self.manage_custom_settings_act = QAction(
            QIcon(gip("custom_settings.png")),
            "Manage Simulation Settings...",
            self
        )

        self.compiled_steppables_act = QAction(
            QIcon(gip("c-plus-plus-128.png")), "Compiled Steppables...", self
        )
        self.compiled_steppables_act.setEnabled(False)

        self.pif_from_vtk_act = QAction("& Generate PIF File from VTK output ...", self)

        self.pif_from_simulation_act = QAction("& Generate PIF File from current snapshot ...", self)
        self.restart_snapshot_from_simulation_act = QAction("& Generate Restart Snapshot", self)

        self.screenshot_description_browser_act = QAction("& Open Screenshot Description Browser", self)
        self.movie_generator_act = QAction(QIcon(gip("video-camera-blue.png")), "& Generate Simulation Movies...", self)

        self.config_act.setWhatsThis(
            """<b>Generate PIF file from current simulation snapshot </b>"""
        )

    def init_window_actions(self):
        """
        initializes Window Actions
        :return:
        """

        self.new_graphics_window_act = QAction(QIcon(gip("kcmkwm.png")), "&New Graphics Window", self)
        self.new_graphics_window_act.setShortcut(self.tr("Ctrl+I"))

        self.tile_act = QAction("Tile", self)
        self.cascade_act = QAction("Cascade", self)

        self.minimize_all_graphics_windows_act = QAction("Minimize All Graphics Windows", self)

        self.minimize_all_graphics_windows_act.setShortcut(self.tr("Ctrl+Alt+M"))

        self.restore_all_graphics_windows_act = QAction("Restore All Graphics Windows", self)
        self.restore_all_graphics_windows_act.setShortcut(self.tr("Ctrl+Alt+N"))

        self.close_active_window_act = QAction("Close Active Window", self)
        self.close_active_window_act.setShortcut(self.tr("Ctrl+F4"))

    def init_help_actions(self):
        """
        initializes Help Actions
        :return:
        """

        self.quick_act = QAction("&Quick Start", self)
        self.quick_act.triggered.connect(self.__open_manuals_webpage)
        self.tutor_act = QAction("&Tutorials", self)
        self.tutor_act.triggered.connect(self.__open_manuals_webpage)
        self.ref_man_act = QAction(QIcon(gip("man.png")), "&Reference Manual", self)
        self.ref_man_act.triggered.connect(self.__open_manuals_webpage)
        self.about_act = QAction(QIcon(gip("cc3d_64x64_logo.png")), "&About CompuCell3D", self)
        self.about_act.triggered.connect(self.__about)

        #TODO translate other QActions?
        self.demo_menu_act = QAction(QApplication.translate('ViewManager', "Open Demo..."), self)
        self.demo_menu_act.triggered.connect(self.__open_demo_menu)

        self.check_update_act = QAction("Check for CC3D Updates", self)
        self.check_update_act.triggered.connect(self.__check_update)
        self.display_no_update_info = False

        self.whats_this_act = QAction(QIcon(gip("whatsThis.png")), "&What's This?", self)
        self.whats_this_act.setWhatsThis(
            """<b>Display context sensitive help</b>"""
            """<p>In What's This? mode, the mouse cursor shows an arrow with a question"""
            """ mark, and you can click on the interface elements to get a short"""
            """ description of what they do and how to use them. In dialogs, this"""
            """ feature can be accessed using the context help button in the"""
            """ titlebar.</p>"""
        )
        self.whats_this_act.triggered.connect(self.whats_this)

    def check_version(self, check_interval=-1, display_no_update_info=False):
        """
        This function checks if new CC3D version is available
        :return:None
        """

        # checking if cc3d is running in nanohub. if it is do not check for updates (it'll be blocked by their firewall)
        if 'NANOHUB_SIM' in environ:
            return

        # here we decide whether the information about no new updates is displayed or not. For automatic update checks
        # this information should not be displayed. For manual update checks we need to inform the user
        # that there are no updates

        self.display_no_update_info = display_no_update_info

        # determine if check is necessary - for now we check every week in order
        # not to bother users with too many checks
        last_version_check_date = Configuration.getSetting('LastVersionCheckDate')

        today = datetime.date.today()

        old_date = datetime.date(int(last_version_check_date[:4]), int(last_version_check_date[4:6]),
                                 int(last_version_check_date[6:]))
        t_delta = today - old_date

        if t_delta.days < check_interval:
            # check for CC3D recently
            return
        else:
            print('WILL DO THE CHECK')

        if requests_web_fetcher_available:
            self.version_fetcher = WebFetcherRequests(_parent=self)
        else:
            self.version_fetcher = WebFetcher(_parent=self)

        self.version_fetcher.gotWebContentSignal.connect(self.process_version_check)
        self.version_fetcher.fetch(self.cc3d_updates_url)

    @staticmethod
    def parse_release_metadata(content):
        """
        Parse the JSON release metadata consumed by the update checker.

        An empty dictionary indicates malformed or incomplete remote data.
        Returning an empty dictionary lets the periodic update check fail
        silently without presenting a misleading update message.
        """
        if content is None or not str(content).strip():
            print(f'{MODULENAME} Could not parse empty release metadata response')
            return {}

        try:
            metadata = json.loads(content)
        except (TypeError, ValueError) as error:
            print(f'{MODULENAME} Could not parse release metadata JSON: {error}')
            return {}

        if not isinstance(metadata, dict):
            print(f'{MODULENAME} Release metadata must be a JSON object')
            return {}

        required_fields = ('version', 'revision', 'whats_new', 'release_url')
        missing_fields = [field for field in required_fields if field not in metadata]
        if missing_fields:
            print(f'{MODULENAME} Release metadata missing fields: {", ".join(missing_fields)}')
            return {}

        version = metadata['version']
        revision = metadata['revision']
        whats_new = metadata['whats_new']
        release_url = metadata['release_url']

        if not isinstance(version, str) or not version.strip():
            print(f'{MODULENAME} Release metadata has an invalid version')
            return {}

        if isinstance(revision, bool) or not isinstance(revision, (int, str)):
            print(f'{MODULENAME} Release metadata has an invalid revision')
            return {}
        try:
            int(revision)
        except (TypeError, ValueError):
            print(f'{MODULENAME} Release metadata has an invalid revision')
            return {}

        if not isinstance(whats_new, list) or not all(isinstance(item, str) for item in whats_new):
            print(f'{MODULENAME} Release metadata has an invalid whats_new list')
            return {}

        if not isinstance(release_url, str) or not release_url.strip():
            print(f'{MODULENAME} Release metadata has an invalid release_url')
            return {}

        return metadata

    @staticmethod
    def check_if_running_latest_version(latest_version, latest_revision):
        """
        Checks if latest available version is "greater" than current software version
        :param latest_version:
        :param latest_revision:
        :return:
        """
        instance_version = cc3d.__version__
        instance_revision = cc3d.__revision__

        try:
            latest_version_number = int(latest_version.replace('.', ''))
        except (AttributeError, TypeError, ValueError):
            # this can happen when the page gets "decorated" by e.g. your hotel network
            # will have to come up with a better way of dealing with it
            return True

        latest_revision_number = int(latest_revision)
        instance_version_number = int(instance_version.replace('.', ''))
        instance_revision_number = int(instance_revision)

        if latest_version_number > instance_version_number:
            return False

        elif latest_version_number == instance_version_number and latest_revision_number > instance_revision_number:
            return False

        return True

    def process_version_check(self, version_str, url_str=None):
        """
        Process JSON release metadata and inform users about available updates.
        The release URL from the metadata is used for the upgrade link.
        :param version_str: JSON release metadata content
        :param url_str: URL from which the metadata was fetched
        :return: None
        """
        if url_str is None:
            url_str = self.cc3d_updates_url

        if version_str is None or not str(version_str).strip():
            print(f'{MODULENAME} Could not fetch release metadata from {url_str}')
            self._show_update_check_failure()
            return

        release_metadata = self.parse_release_metadata(version_str)
        if not release_metadata:
            self._show_update_check_failure()
            return

        current_version = release_metadata['version']
        current_revision = release_metadata['revision']
        whats_new_list = release_metadata['whats_new']

        encourage_update = False
        display_new_version_info = False
        running_latest_version = self.check_if_running_latest_version(latest_version=current_version,
                                                                      latest_revision=current_revision)

        if self.display_no_update_info:
            display_new_version_info = True
            if not running_latest_version:
                encourage_update = True
        else:
            if not running_latest_version:
                display_new_version_info = True
                encourage_update = True

        today = datetime.date.today()
        today_date_str = today.strftime('%Y%m%d')

        Configuration.setSetting('LastVersionCheckDate', today_date_str)

        if encourage_update:
            message = f'New version of CompuCell3D is available - {current_version} rev. {current_revision}. ' \
                      f'Would you like to upgrade? <br> If so click <b>Yes</b>, remove old installation directory ' \
                      f'and reinstall CC3D using installer from sourceforge.net.'
            title = "New Version Available"
        else:
            message = f'You have latest version - {current_version} rev. {current_revision}. ' \
                      'Here is the list of recent features:'
            title = "You have the latest version. No need to upgrade"

        if len(whats_new_list):
            message += '<p><b>New Features:</b></p>'
            for whats_new_item in whats_new_list:
                message += '<p> * ' + whats_new_item + '</p>'
            message += '</br></br>'  # adding new lines

            # message += '<p>When you click <b>YES</b> Player will close and update console will pop up. ' \
            #            'Please follow instructions on the pop up screen </p>'

        if display_new_version_info:
            if encourage_update:
                buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            else:
                buttons = QMessageBox.StandardButton.Ok

            ret = QMessageBox.information(self, title, message, buttons)

            if ret == QMessageBox.StandardButton.Yes:
                # self.do_update(package_name='compucell3d', version=current_version)
                QDesktopServices.openUrl(QUrl(release_metadata['release_url']))

        elif self.display_no_update_info:
            ret = QMessageBox.information(self, 'Software update check', 'You are running latest version of CC3D.',
                                          QMessageBox.StandardButton.Ok)

    def _show_update_check_failure(self):
        """Notify the user only when an update check was requested manually."""
        if self.display_no_update_info:
            QMessageBox.warning(
                self,
                'Software update check',
                'The latest CC3D release could not be checked at this time. Please try again later.',
                QMessageBox.StandardButton.Ok
            )

    def __check_update(self):
        """
        This slot checks for CC3D updates
        :return:None
        """

        self.check_version(check_interval=-1, display_no_update_info=True)

    def __open_demo_menu(self):
        self.demo_browser = ref(DemoBrowser(parent=self))
        self.demo_browser().exec()

    def do_update(self, package_name: str, version: str) -> None:
        """
        launches script that updates CC3D. opens new terminal so that users can monitor progress of the update and
        report any issues
        :param package_name: name of the package
        :param version: version of the package
        :return: None
        """

        posix = True
        if sys.platform.startswith('win'):
            posix = False

        cmd = f'{sys.executable} {update_cc3d.__file__} --package={package_name} --version={version}'
        args = shlex.split(cmd, posix=posix)
        if sys.platform.startswith('win'):
            subprocess.Popen(args, creationflags=subprocess.CREATE_NEW_CONSOLE)
        # elif sys.platform.startswith('darwin'):
        else:
            trm = Terminal()
            trm.execute(terminal='', title='update cc3d',
                        script=[cmd, 'read -n1 -rsp press\\ any\\ key\\ to\\ continue\\ ...'],
                        cwd=None, wait=None, profile=None)

        sys.exit(0)

    @staticmethod
    def __open_manuals_webpage():
        """
        Opens a web page with CompuCell3D manuals
        :return:
        """
        QDesktopServices.openUrl(QUrl('http://www.compucell3d.org/Manuals'))

    def __about(self):
        version_str = '4.2.2'
        revision_str = '0'

        try:
            version_str = cc3d.__version__
            revision_str = cc3d.__revision__
            commit_label = cc3d.__githash__
        except ImportError:
            pass

        about_text = "<h2>CompuCell3D</h2> Version: " + version_str + " Revision: " + revision_str + "" \
                         "<br /> Commit Tag: " + commit_label + "<br />" \
                          "Copyright &copy; Biocomplexity Institute, <br />\
                          Indiana University, Bloomington, IN\
                          <p><b>CompuCell Player</b> is a visualization engine for CompuCell.</p>"
        more_info_text = "More information " \
                         "at:<br><a href=\"https://www.compucell3d.org/\">https://www.compucell3d.org/</a>"

        l_version_string = "<br><br><small><small>Support library information:<br>Python runtime version: " \
                           "%s<br>Qt runtime version: %s<br>Qt compile-time version: " \
                           "%s<br>PyQt version: %s</small></small>" % \
                           (str(sys.version_info[0]) + "." + str(sys.version_info[1]) + "." + str(
                               sys.version_info[2]) + " - " + str(sys.version_info[3]) + " - " + str(
                               sys.version_info[4]),
                            qVersion(), QT_VERSION_STR, PYQT_VERSION_STR)

        QMessageBox.about(self, "CompuCell3D", about_text + more_info_text + l_version_string)

    @staticmethod
    def whats_this():
        """
        Private slot called in to enter Whats This mode.
        """
        QWhatsThis.enterWhatsThisMode()

    def __TBMenuTriggered(self, act):
        """
        Private method to handle the toggle of a toolbar.
        
        @param act reference to the action that was triggered (QAction)
        """

        name = str(act.data().toString())
        if name:
            tb = self.__toolbars[name][1]
            if act.isChecked():
                tb.show()
            else:
                tb.hide()
