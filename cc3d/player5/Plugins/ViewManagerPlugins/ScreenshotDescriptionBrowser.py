import sys
import json
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *
from cc3d.player5.Plugins.ViewManagerPlugins import ui_screenshot_description_browser
from cc3d.player5.Plugins.ViewManagerPlugins.QJsonBrowser import QJsonModel, QJsonTreeView
import weakref
import cc3d
from cc3d import CompuCellSetup
from cc3d.CompuCellSetup.utils import standard_screenshot_file
from typing import Optional
from pathlib import Path
import shutil


class ScreenshotDescriptionBrowser(QDialog, ui_screenshot_description_browser.Ui_screenshotDescriptionDialog):

    def __init__(self, parent=None):
        super(ScreenshotDescriptionBrowser, self).__init__(parent)
        self.stv = weakref.ref(parent)
        self.model = None
        self.view = None

        if sys.platform.startswith('win'):
            # dialogs without context help - only close button exists
            self.setWindowFlags(Qt.WindowType.Drawer)

        self.projectPath = ""

        self.setupUi(self)

        self.updateUi()

    def updateUi(self):
        """

        :return:
        """
        self.clear_screenshots_PB.clicked.connect(self.clear_screenshots)
        self.delete_selected_PB.clicked.connect(self.delete_selected_screenshot)
        self.scr_list_LW.currentItemChanged.connect(self.handle_selection_change)

    def handle_selection_change(self):
        has_selection = self.scr_list_LW.currentItem() is not None
        self.delete_selected_PB.setEnabled(has_selection)

    def clear_screenshots(self):
        print('deleting your screenshots')
        ret = QMessageBox.warning(self, 'Screenshot Configuration Removal',
                                  'Are you sure you want to delete screenshot '
                                  'configuration from .cc3d project folder?',
                                  QMessageBox.StandardButton.No | QMessageBox.StandardButton.Yes)
        if ret == QMessageBox.StandardButton.Yes:
            stv: cc3d.player5.Plugins.ViewManagerPlugins.SimpleTabView.SimpleTabView = self.stv()
            scr_desc_json_pth = self.get_screenshot_description_fname(stv=stv)
            if scr_desc_json_pth is not None:
                if scr_desc_json_pth.parent.is_dir():
                    shutil.rmtree(str(scr_desc_json_pth.parent))
                    if stv is not None and stv.screenshotManager is not None:
                        stv.screenshotManager.clear_screenshot_data()
                    self.load()

    def enable_delete_screenshots(self, flag: bool) -> None:
        self.clear_screenshots_PB.setEnabled(flag)

    def delete_selected_screenshot(self):
        item = self.scr_list_LW.currentItem()
        if not item:
            return

        key = item.text()

        ret = QMessageBox.warning(
            self,
            'Delete Screenshot Definition',
            f'Are you sure you want to delete screenshot:\n\n{key}',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

        stv = self.stv()
        scr_desc_json_pth = self.get_screenshot_description_fname(stv)
        screenshot_manager = None if stv is None else stv.screenshotManager

        if scr_desc_json_pth is None or not scr_desc_json_pth.exists():
            QMessageBox.warning(self, "Error", "Screenshot description file not found.")
            return

        if screenshot_manager is not None:
            if not screenshot_manager.delete_screenshot_data(item.text()):
                QMessageBox.warning(self, "Error", f"Screenshot key '{key}' not found.")
                return

            screenshot_manager.serialize_screenshot_data()
        else:
            # load JSON
            with open(scr_desc_json_pth, "r") as f:
                document = json.load(f)

            # delete entry
            ss_data = document.get("ScreenshotData", {})
            if key in ss_data:
                del ss_data[key]
            else:
                QMessageBox.warning(self, "Error", f"Screenshot key '{key}' not found.")
                return

            # save JSON
            with open(scr_desc_json_pth, "w") as f:
                json.dump(document, f, indent=4)

        # refresh UI
        self.load()

    def load(self):
        stv: cc3d.player5.Plugins.ViewManagerPlugins.SimpleTabView.SimpleTabView = self.stv()

        scr_desc_no_found_msg_str = 'Could not find screenshot description file. ' \
                                    'Make sure simulation is running (and ideally is paused) ' \
                                    'and you have generated screenshot description file - by clicking camera button'

        scr_desc_json_pth = self.get_screenshot_description_fname(stv=stv)

        self.enable_delete_screenshots(False)

        if scr_desc_json_pth is None:
            # Populate the list with a message
            self.scr_list_LW.clear()
            self.scr_list_LW.addItem(scr_desc_no_found_msg_str)

            # Clear JSON tree
            if self.model is not None:
                document = {}
                self.model.load(document)

            return

        self.view = QJsonTreeView()
        self.model = QJsonModel()

        self.view.setModel(self.model)

        with open(scr_desc_json_pth, 'r') as j_in:

            document = json.load(j_in)

        try:
            available_screenshots = list(document['ScreenshotData'].keys())
            available_screenshots_str = '\n'.join(available_screenshots)
        except KeyError:
            available_screenshots_str = 'COULD NOT FIND SCREENSHOT CONFIGURATION'

        self.scr_list_LW.clear()
        self.scr_list_LW.addItems(available_screenshots)

        self.model.load(document)
        # Sanity check
        assert (
                json.dumps(self.model.json(), sort_keys=True) ==
                json.dumps(document, sort_keys=True)
        )
        self.enable_delete_screenshots(True)
        self.v_layout.insertWidget(3, self.view, stretch=10)

    def get_screenshot_description_fname(self, stv) -> Optional[Path]:

        scr_desc_json_pth = None
        if stv is None or stv.screenshotManager is None:
            # When not running
            sim_file_name = CompuCellSetup.persistent_globals.simulation_file_name

            if sim_file_name is None or sim_file_name == '':
                return None

            scr_desc_json_pth = Path(standard_screenshot_file(sim_file_name, must_exist=False))
        else:
            # When running
            scr_desc_json_pth = Path(stv.screenshotManager.get_screenshot_filename())

        if not scr_desc_json_pth.exists():
            return None

        return scr_desc_json_pth
