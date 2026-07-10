import sys
import os
import tempfile
import subprocess

# --- EXE Path Fix: यह कोड पैक की गई फाइल्स को सही जगह ढूंढने में मदद करेगा ---
if getattr(sys, 'frozen', False):
    base_path = sys._MEIPASS
    os.environ["PATH"] += os.pathsep + base_path
else:
    base_path = os.path.dirname(os.path.abspath(__file__))
# -------------------------------------------------------------------------

# Pygame Hide Welcome Message
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = "hide"
import pygame

from PyQt5.QtWidgets import (QApplication, QMainWindow, QListWidget, QWidget,
                             QVBoxLayout, QPushButton, QLabel, QFileDialog,
                             QMessageBox, QStackedWidget, QSpinBox, QComboBox, 
                             QProgressBar, QCheckBox)
from PyQt5.QtCore import Qt, pyqtSignal, QThread, QEvent

from moviepy.editor import (AudioFileClip, VideoFileClip, ImageClip, CompositeAudioClip, 
                            afx, vfx, ColorClip, CompositeVideoClip, 
                            concatenate_videoclips, concatenate_audioclips)
from proglog import ProgressBarLogger

# --- नई लाइब्रेरीज ---
from pydub import AudioSegment
from pydub.silence import split_on_silence
import numpy as np
import requests
import webbrowser

# ऐप का मौजूदा वर्ज़न
APP_VERSION = 1.1

# --- कस्टम प्रोग्रेस लॉगर ---
class MyLogger(ProgressBarLogger):
    def __init__(self, progress_signal, text_signal, lang):
        super().__init__()
        self.progress_signal = progress_signal
        self.text_signal = text_signal
        self.lang = lang
        self.current_bar = None

    def bars_callback(self, bar, attr, value, old_value=None):
        if self.current_bar != bar:
            self.current_bar = bar
            if bar == 'chunk':
                msg = "Processing Audio" if self.lang == "English" else "ऑडियो प्रोसेस हो रहा है"
            elif bar == 't':
                msg = "Processing Video" if self.lang == "English" else "वीडियो प्रोसेस हो रहा है"
            else:
                msg = f"Processing {bar}" if self.lang == "English" else f"{bar} प्रोसेस हो रहा है"
            
            self.text_signal.emit(msg)

        total = self.bars[bar]['total']
        if total > 0:
            percent = int((value / total) * 100)
            self.progress_signal.emit(percent)

# --- कस्टम स्पिन बॉक्स ---
class CustomTimeSpinBox(QSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Up: self.setValue(self.value() + 60)
        elif event.key() == Qt.Key_Down: self.setValue(self.value() - 60)
        elif event.key() == Qt.Key_Right: self.setValue(self.value() + 1)
        elif event.key() == Qt.Key_Left: self.setValue(self.value() - 1)
        else: super().keyPressEvent(event)

class CustomVolumeSpinBox(QSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.lineEdit().installEventFilter(self)
    def eventFilter(self, obj, event):
        if obj == self.lineEdit() and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Up: self.setValue(self.value() + 5); return True
            elif event.key() == Qt.Key_Down: self.setValue(self.value() - 5); return True
            elif event.key() == Qt.Key_Right: self.setValue(self.value() + 1); return True
            elif event.key() == Qt.Key_Left: self.setValue(self.value() - 1); return True
        return super().eventFilter(obj, event)

# --- एडवांस स्क्रबर बटन ---
class ScrubberButton(QPushButton):
    key_pressed = pyqtSignal(object)
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right):
            self.key_pressed.emit(event)
        else:
            super().keyPressEvent(event)

# --- 1. वर्कर थ्रेड ---
class PipelineWorkerThread(QThread):
    progress = pyqtSignal(str)
    progress_val = pyqtSignal(int)
    finished = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, main_file, output_path, tasks, lang):
        super().__init__()
        self.main_file = main_file
        self.output_path = output_path
        self.tasks = tasks
        self.lang = lang

    def run(self):
        try:
            msg_load = "Loading main file..." if self.lang == "English" else "मुख्य फाइल लोड हो रही है..."
            self.progress.emit(msg_load)
            self.progress_val.emit(0)
            
            is_video = self.main_file.lower().endswith(('.mp4', '.mkv', '.avi', '.mov'))
            is_image = self.main_file.lower().endswith(('.jpg', '.jpeg', '.png'))

            if is_video:
                clip = VideoFileClip(self.main_file)
            elif is_image:
                clip = ImageClip(self.main_file)
            else:
                clip = AudioFileClip(self.main_file)

            total_tasks = len(self.tasks)
            
            for index, task in enumerate(self.tasks):
                msg_effect = f"Applying effect {index + 1} / {total_tasks}..." if self.lang == "English" else f"इफेक्ट {index + 1} / {total_tasks} लगाया जा रहा है..."
                self.progress.emit(msg_effect)
                
                if task['type'] == 'trim':
                    start_cut = task['start_time']
                    end_cut = clip.duration - task['end_time']
                    if start_cut >= end_cut:
                        err_msg = "Trim time exceeds total duration!" if self.lang == "English" else "काटने का समय फाइल की कुल लंबाई से ज़्यादा हो गया है!"
                        raise ValueError(err_msg)
                    clip = clip.subclip(start_cut, end_cut)

                elif task['type'] == 'middle_cut':
                    if is_image:
                        continue 
                    start_cut = task['start_time']
                    end_cut = task['end_time']
                    if start_cut >= end_cut or end_cut > clip.duration:
                        err_msg = "Invalid cut times!" if self.lang == "English" else "काटने का समय गलत है या फाइल से बड़ा है!"
                        raise ValueError(err_msg)
                    part1 = clip.subclip(0, start_cut)
                    part2 = clip.subclip(end_cut, clip.duration)
                    clip = concatenate_videoclips([part1, part2]) if is_video else concatenate_audioclips([part1, part2])

                elif task['type'] == 'mix':
                    audio2 = AudioFileClip(task['path2'])
                    if clip.duration > audio2.duration:
                        audio2 = afx.audio_loop(audio2, duration=clip.duration)
                    else:
                        audio2 = audio2.subclip(0, clip.duration)
                    
                    audio2 = audio2.volumex(task['vol2'] / 100.0)
                    
                    if is_video or is_image:
                        if getattr(clip, 'audio', None) is not None:
                            audio1 = clip.audio.volumex(task['vol1'] / 100.0)
                            mixed_audio = CompositeAudioClip([audio1, audio2])
                        else:
                            mixed_audio = audio2
                        clip = clip.set_audio(mixed_audio)
                    else:
                        audio1 = clip.volumex(task['vol1'] / 100.0)
                        clip = CompositeAudioClip([audio1, audio2])

                elif task['type'] == 'sfx_overlay':
                    sfx_audio = AudioFileClip(task['sfx_path']).set_start(task['start_time'])
                    if getattr(clip, 'audio', None) is not None:
                        new_audio = CompositeAudioClip([clip.audio, sfx_audio])
                    else:
                        new_audio = sfx_audio
                    clip = clip.set_audio(new_audio)

                elif task['type'] == 'replace_audio':
                    new_audio = AudioFileClip(task['audio_path'])
                    if is_image:
                        clip = clip.set_duration(new_audio.duration).set_audio(new_audio)
                    else:
                        if clip.duration > new_audio.duration:
                            new_audio = afx.audio_loop(new_audio, duration=clip.duration)
                        else:
                            new_audio = new_audio.subclip(0, clip.duration)
                        clip = clip.set_audio(new_audio)

                    anim_type = task.get('anim_type', 'none')
                    if anim_type == 'zoom_in' and (is_image or is_video):
                        clip = clip.resize(lambda t: 1 + 0.15 * (t / clip.duration))
                    elif anim_type == 'spin_in' and (is_image or is_video):
                        clip = clip.rotate(lambda t: (360 * t / 1.5) if t < 1.5 else 0)

                    platform = task.get('platform', 'original')
                    if platform in ['whatsapp', 'reels'] and (is_image or is_video):
                        bg = ColorClip(size=(1080, 1920), color=(0,0,0)).set_duration(clip.duration)
                        clip = clip.resize(width=1080)
                        if clip.h > 1920:
                            clip = clip.resize(height=1920)
                        clip = CompositeVideoClip([bg, clip.set_position("center")])

                    f_type = task.get('filter_type')
                    if f_type == 'bw':
                        clip = clip.fx(vfx.blackwhite)
                    elif f_type == 'vibrant':
                        clip = clip.fx(vfx.colorx, 1.3)

                    if task.get('apply_fade') and (is_image or is_video):
                        clip = clip.fx(vfx.fadein, 2).fx(vfx.fadeout, 2)

            if is_image and getattr(clip, 'duration', None) is None:
                err_msg = "Please use 'Photo/Video & Music Mixer' to add audio to the image!" if self.lang == "English" else "कृपया फोटो के साथ ऑडियो जोड़ने के लिए 'फोटो/वीडियो और म्यूजिक मिक्सर' टूल का उपयोग करें!"
                raise ValueError(err_msg)

            logger = MyLogger(self.progress_val, self.progress, self.lang)
            
            if is_video or is_image:
                temp_audio_file = f"{self.output_path}_temp.m4a"
                fps = clip.fps if getattr(clip, 'fps', None) else 24
                clip.write_videofile(
                    self.output_path, 
                    fps=fps,
                    codec="libx264", 
                    audio_codec="aac", 
                    temp_audiofile=temp_audio_file,
                    remove_temp=True,
                    logger=logger
                )
            else:
                clip.write_audiofile(self.output_path, fps=44100, logger=logger)
            
            clip.close()
            self.progress_val.emit(100)
            msg_success = "Success! Final file saved." if self.lang == "English" else "सफलता! फाइल सेव हो गई।"
            self.finished.emit(msg_success)
            
        except Exception as e:
            msg_err = f"Error: {str(e)}" if self.lang == "English" else f"त्रुटि: {str(e)}"
            self.error.emit(msg_err)

# --- 2. मुख्य एप्लीकेशन क्लास ---
class SmartEditorApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(750, 750)
        
        pygame.mixer.init()
        
        self.task_queue = []
        self.main_file_path = ""
        self.mix_path2 = ""
        self.merger_audio_path = ""
        self.current_lang = "English"
        self.is_previewing = False
        
        self.split_audio_clip = None
        self.current_pos = 0.0
        self.split_start_mark = None
        self.split_end_mark = None
        self.sfx_chopped_files = [] 

        self.texts = {
            "English": {
                "window_title": f"Smart Audio Video Editor (v{APP_VERSION})",
                "welcome_title": "Welcome to Smart Editor.",
                "lang_lbl": "Select Language:",
                "select_main_btn": "1. Select main media file (Audio/Video/Photo)",
                "no_main_file": "No main file selected",
                "tool_inst": "2. Select a tool:",
                "trim_tool_item": "Trim Tool", 
                "mix_tool_item": "Mix Tool",
                "merger_tool_item": "Photo/Video & Music Mixer",
                "adv_split_tool_item": "Advance Split Tool", 
                "sfx_tool_item": "Smart SFX Tool",
                "open_tool_btn": "3. Open selected tool",
                "queue_status": "Effects in queue: {count}",
                "process_btn": "4. Apply effects and Save",
                
                "trim_title": "Trim Tool",
                "trim_start": "Cut from start:",
                "trim_end": "Cut from end:",
                "trim_add_btn": "Add to queue",
                "back_btn": "Back to main screen",
                
                "mix_title": "Mix Tool",
                "mix_vol1": "Main file volume (%):",
                "mix_btn2": "Select background file",
                "mix_lbl2_no": "Background: None",
                "mix_vol2": "Background volume (%):",
                "mix_add_btn": "Add to queue",
                
                "merger_title": "Photo/Video & Music Mixer",
                "merger_btn": "Select Audio / Music",
                "merger_lbl_no": "Audio: None",
                "merger_platform": "Select Target Platform:",
                "merger_anim": "Select Animation Effect:",
                "merger_fade": "Apply Cinematic Fade In & Fade Out",
                "merger_filter": "Select Video Filter:",
                "merger_add_btn": "Add to queue",
                
                "adv_split_title": "Advance Split Tool",
                "adv_split_inst": "Focus the button below. Use Up/Down (1m), Left/Right (1s), Shift+Left/Right (0.1s)",
                "adv_split_scrubber": "Scrubber: Position {pos} sec. (Press Arrow Keys)",
                "adv_split_mark_start": "Mark Start Cut",
                "adv_split_mark_end": "Mark End Cut",
                "adv_split_quick_cut": "Quick 1-Second Delete",
                "adv_split_status": "Status: Ready",
                "adv_split_add_btn": "Add cut to queue",

                "sfx_title": "Smart SFX Tool",
                "sfx_load_btn": "Select Audio with Sound Effects",
                "sfx_status": "Status: No SFX loaded",
                "sfx_play_btn": "Play Selected Effect",
                "sfx_lock_btn": "Lock Effect at Current Position",
                
                "preview_btn": "Play / Preview Changes",
                "undo_btn": "Undo Last Effect",
                "undo_msg": "Last effect removed!",
                "previewing_msg": "Generating preview, please wait...",
                "update_btn": "Check for Updates"
            },
            "Hindi": {
                "window_title": f"स्मार्ट ऑडियो वीडियो एडिटर (v{APP_VERSION})",
                "welcome_title": "स्मार्ट एडिटर में आपका स्वागत है।",
                "lang_lbl": "भाषा चुनें:",
                "select_main_btn": "1. मुख्य मीडिया फाइल चुनें (ऑडियो/वीडियो/फोटो)",
                "no_main_file": "कोई फाइल नहीं चुनी गई",
                "tool_inst": "2. टूल चुनें:",
                "trim_tool_item": "ट्रिम टूल",
                "mix_tool_item": "मिक्स टूल (बैकग्राउंड म्यूजिक)",
                "merger_tool_item": "फोटो/वीडियो और म्यूजिक मिक्सर",
                "adv_split_tool_item": "एडवांस स्प्लिट टूल",
                "sfx_tool_item": "स्मार्ट साउंड इफ़ेक्ट टूल", 
                "open_tool_btn": "3. टूल खोलें",
                "queue_status": "कतार में इफेक्ट्स: {count}",
                "process_btn": "4. सेव करें",
                
                "trim_title": "ट्रिम टूल",
                "trim_start": "शुरू से काटें:",
                "trim_end": "अंत से काटें:",
                "trim_add_btn": "कतार में जोड़ें",
                "back_btn": "वापस जाएँ",
                
                "mix_title": "मिक्स टूल",
                "mix_vol1": "मुख्य फाइल वॉल्यूम (%):",
                "mix_btn2": "बैकग्राउंड फाइल चुनें",
                "mix_lbl2_no": "बैकग्राउंड: कोई नहीं",
                "mix_vol2": "बैकग्राउंड वॉल्यूम (%):",
                "mix_add_btn": "कतार में जोड़ें",
                
                "merger_title": "फोटो/वीडियो और म्यूजिक मिक्सर",
                "merger_btn": "ऑडियो / म्यूजिक चुनें",
                "merger_lbl_no": "ऑडियो: कोई नहीं",
                "merger_platform": "कहाँ अपलोड करना है? (प्लेटफ़ॉर्म चुनें):",
                "merger_anim": "एनिमेशन इफ़ेक्ट चुनें:",
                "merger_fade": "सिनेमैटिक फेड (Fade) इफ़ेक्ट लगाएं",
                "merger_filter": "वीडियो फ़िल्टर चुनें:",
                "merger_add_btn": "कतार में जोड़ें",
                
                "adv_split_title": "एडवांस स्प्लिट टूल",
                "adv_split_inst": "नीचे बटन पर फोकस रखें। एरो कीज़ से आवाज़ ढूँढें (Up/Down=1m, L/R=1s, Shift+L/R=0.1s)",
                "adv_split_scrubber": "पोजीशन: {pos} सेकंड। (आवाज़ सुनने के लिए Arrow दबाएं)",
                "adv_split_mark_start": "कट की शुरुआत मार्क करें (Start)",
                "adv_split_mark_end": "कट का अंत मार्क करें (End)",
                "adv_split_quick_cut": "तुरंत 1-सेकंड डिलीट करें",
                "adv_split_status": "स्टेटस: तैयार",
                "adv_split_add_btn": "कतार में जोड़ें",

                "sfx_title": "स्मार्ट साउंड इफ़ेक्ट टूल",
                "sfx_load_btn": "साउंड इफ़ेक्ट वाली ऑडियो फाइल चुनें",
                "sfx_status": "स्टेटस: फाइल का इंतज़ार...",
                "sfx_play_btn": "चुना हुआ इफ़ेक्ट प्ले करके सुनें",
                "sfx_lock_btn": "इस इफ़ेक्ट को वीडियो में यहाँ लॉक (Lock) करें",
                
                "preview_btn": "प्ले / बदलाव सुनें",
                "undo_btn": "अनडू (पिछला बदलाव हटाएं)",
                "undo_msg": "पिछला इफ़ेक्ट हटा दिया गया!",
                "previewing_msg": "प्रीव्यू तैयार हो रहा है, कृपया प्रतीक्षा करें...",
                "update_btn": "नया अपडेट चेक करें"
            }
        }

        self.stacked_widget = QStackedWidget()
        self.setCentralWidget(self.stacked_widget)

        self.setup_main_page()
        self.setup_trim_page()
        self.setup_mix_page()
        self.setup_merger_page()
        self.setup_adv_split_page() 
        self.setup_sfx_page()

        self.stacked_widget.setCurrentWidget(self.main_page)
        self.update_ui_texts()

    def check_for_updates(self):
        # यहाँ आपका गिटहब लिंक सही तरीके से सेट कर दिया गया है
        version_url = "https://raw.githubusercontent.com/bs8249144-debug/smart-audio-video-editor/main/version.txt"
        release_url = "https://github.com/bs8249144-debug/smart-audio-video-editor/releases"
        
        try:
            self.update_btn.setText("Checking..." if self.current_lang == "English" else "चेक किया जा रहा है...")
            self.update_btn.repaint()
            
            response = requests.get(version_url, timeout=5)
            if response.status_code == 200:
                latest_version = float(response.text.strip())
                
                if latest_version > APP_VERSION:
                    msg = f"New version {latest_version} is available! Do you want to download it?" if self.current_lang == "English" else f"नया वर्ज़न {latest_version} आ गया है! क्या आप इसे डाउनलोड करना चाहते हैं?"
                    reply = QMessageBox.question(self, "Update Available", msg, QMessageBox.Yes | QMessageBox.No)
                    if reply == QMessageBox.Yes:
                        webbrowser.open(release_url)
                else:
                    msg = "You are using the latest version." if self.current_lang == "English" else "आप पहले से ही सबसे नया वर्ज़न इस्तेमाल कर रहे हैं।"
                    QMessageBox.information(self, "Up to date", msg)
            else:
                raise Exception("URL not found")
                
        except Exception as e:
            msg = "Could not check for updates. Make sure 'version.txt' exists on your GitHub." if self.current_lang == "English" else "अपडेट चेक नहीं हो पाया। कृपया सुनिश्चित करें कि गिटहब पर version.txt फाइल मौजूद है।"
            QMessageBox.warning(self, "Error", msg)
        finally:
            self.update_btn.setText(self.get_text("update_btn"))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.go_to_main()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            focus_widget = QApplication.focusWidget()
            if isinstance(focus_widget, QPushButton):
                focus_widget.click()
            elif isinstance(focus_widget, QListWidget):
                if focus_widget == getattr(self, 'tool_list', None):
                    self.open_selected_tool()
                elif focus_widget == getattr(self, 'sfx_list', None):
                    self.play_selected_sfx()

    def get_text(self, key):
        return self.texts[self.current_lang][key]

    def change_language(self, lang_text):
        self.current_lang = "Hindi" if lang_text == "हिन्दी" else "English"
        self.update_ui_texts()

    def update_ui_texts(self):
        self.setWindowTitle(self.get_text("window_title"))
        self.lang_lbl.setText(self.get_text("lang_lbl"))
        self.title_lbl.setText(self.get_text("welcome_title"))
        self.select_main_btn.setText(self.get_text("select_main_btn"))
        if not self.main_file_path:
            self.main_file_lbl.setText(self.get_text("no_main_file"))
        self.tool_inst_lbl.setText(self.get_text("tool_inst"))
        
        if self.tool_list.count() == 5:
            self.tool_list.item(0).setText(self.get_text("trim_tool_item"))
            self.tool_list.item(1).setText(self.get_text("mix_tool_item"))
            self.tool_list.item(2).setText(self.get_text("merger_tool_item"))
            self.tool_list.item(3).setText(self.get_text("adv_split_tool_item"))
            self.tool_list.item(4).setText(self.get_text("sfx_tool_item"))
            
        self.open_tool_btn.setText(self.get_text("open_tool_btn"))
        self.update_queue_status()
        self.preview_btn.setText(self.get_text("preview_btn"))
        self.undo_btn.setText(self.get_text("undo_btn"))
        self.process_all_btn.setText(self.get_text("process_btn"))
        self.update_btn.setText(self.get_text("update_btn"))
        
        self.trim_title.setText(self.get_text("trim_title"))
        self.trim_start_lbl.setText(self.get_text("trim_start"))
        self.trim_end_lbl.setText(self.get_text("trim_end"))
        self.trim_add_btn.setText(self.get_text("trim_add_btn"))
        self.trim_back_btn.setText(self.get_text("back_btn"))
        
        self.mix_title.setText(self.get_text("mix_title"))
        self.mix_vol1_lbl.setText(self.get_text("mix_vol1"))
        self.mix_btn2.setText(self.get_text("mix_btn2"))
        if not self.mix_path2:
            self.mix_lbl2.setText(self.get_text("mix_lbl2_no"))
        self.mix_vol2_lbl.setText(self.get_text("mix_vol2"))
        self.mix_add_btn.setText(self.get_text("mix_add_btn"))
        self.mix_back_btn.setText(self.get_text("back_btn"))

        self.merger_title.setText(self.get_text("merger_title"))
        self.merger_audio_btn.setText(self.get_text("merger_btn"))
        if not self.merger_audio_path:
            self.merger_audio_lbl.setText(self.get_text("merger_lbl_no"))
        
        self.platform_lbl.setText(self.get_text("merger_platform"))
        self.platform_combo.setAccessibleName(self.get_text("merger_platform"))

        self.fade_cb.setText(self.get_text("merger_fade"))
        
        self.filter_lbl.setText(self.get_text("merger_filter"))
        self.filter_combo.setAccessibleName(self.get_text("merger_filter"))
        
        self.anim_lbl.setText(self.get_text("merger_anim"))
        self.anim_combo.setAccessibleName(self.get_text("merger_anim"))

        self.merger_add_btn.setText(self.get_text("merger_add_btn"))
        self.merger_back_btn.setText(self.get_text("back_btn"))
        
        self.adv_split_title.setText(self.get_text("adv_split_title"))
        self.adv_split_inst.setText(self.get_text("adv_split_inst"))
        self.update_scrubber_text()
        self.adv_split_mark_start_btn.setText(self.get_text("adv_split_mark_start"))
        self.adv_split_mark_end_btn.setText(self.get_text("adv_split_mark_end"))
        self.adv_split_quick_btn.setText(self.get_text("adv_split_quick_cut"))
        self.adv_split_status.setText(self.get_text("adv_split_status"))
        self.adv_split_add_btn.setText(self.get_text("adv_split_add_btn"))
        self.adv_split_back_btn.setText(self.get_text("back_btn"))

        self.sfx_title.setText(self.get_text("sfx_title"))
        self.sfx_load_btn.setText(self.get_text("sfx_load_btn"))
        self.sfx_play_btn.setText(self.get_text("sfx_play_btn"))
        self.sfx_lock_btn.setText(self.get_text("sfx_lock_btn"))
        self.sfx_back_btn.setText(self.get_text("back_btn"))

        curr_plat = self.platform_combo.currentData()
        self.platform_combo.clear()
        if self.current_lang == "English":
            self.platform_combo.addItem("Normal (Original Size)", "original")
            self.platform_combo.addItem("WhatsApp Status", "whatsapp")
            self.platform_combo.addItem("Instagram Reels", "reels")
        else:
            self.platform_combo.addItem("नॉर्मल साइज़", "original")
            self.platform_combo.addItem("व्हाट्सएप स्टेटस", "whatsapp")
            self.platform_combo.addItem("इंस्टाग्राम रील्स", "reels")
        idx = self.platform_combo.findData(curr_plat)
        if idx >= 0: self.platform_combo.setCurrentIndex(idx)

        curr_filter = self.filter_combo.currentData()
        self.filter_combo.clear()
        if self.current_lang == "English":
            self.filter_combo.addItem("Normal", "none")
            self.filter_combo.addItem("Black & White", "bw")
            self.filter_combo.addItem("Vibrant Colors", "vibrant")
        else:
            self.filter_combo.addItem("नॉर्मल", "none")
            self.filter_combo.addItem("ब्लैक एंड व्हाइट", "bw")
            self.filter_combo.addItem("चमकीले रंग", "vibrant")
        idx = self.filter_combo.findData(curr_filter)
        if idx >= 0: self.filter_combo.setCurrentIndex(idx)

        curr_anim = self.anim_combo.currentData()
        self.anim_combo.clear()
        if self.current_lang == "English":
            self.anim_combo.addItem("None", "none")
            self.anim_combo.addItem("Slow Zoom In", "zoom_in")
            self.anim_combo.addItem("Spin In (360 Degree)", "spin_in")
        else:
            self.anim_combo.addItem("कोई नहीं", "none")
            self.anim_combo.addItem("धीरे-धीरे पास आना (Slow Zoom)", "zoom_in")
            self.anim_combo.addItem("घूमते हुए आना (Spin In)", "spin_in")
        idx = self.anim_combo.findData(curr_anim)
        if idx >= 0: self.anim_combo.setCurrentIndex(idx)

    def setup_main_page(self):
        self.main_page = QWidget()
        layout = QVBoxLayout(self.main_page)

        self.lang_lbl = QLabel("")
        layout.addWidget(self.lang_lbl)
        
        self.lang_combo = QComboBox()
        self.lang_combo.addItems(["English", "हिन्दी"])
        self.lang_combo.currentTextChanged.connect(self.change_language)
        layout.addWidget(self.lang_combo)
        layout.addWidget(QLabel("-" * 50))

        self.title_lbl = QLabel("")
        self.title_lbl.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.title_lbl)

        self.select_main_btn = QPushButton("")
        self.select_main_btn.clicked.connect(self.select_main_file)
        layout.addWidget(self.select_main_btn)

        self.main_file_lbl = QLabel("")
        self.main_file_lbl.setStyleSheet("color: darkred; font-weight: bold;")
        self.main_file_lbl.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.main_file_lbl)

        self.tool_inst_lbl = QLabel("")
        layout.addWidget(self.tool_inst_lbl)

        self.tool_list = QListWidget()
        self.tool_list.addItems(["Trim Tool", "Mix Tool", "Photo/Video & Music Mixer", "Advance Split Tool", "Smart SFX Tool"])
        layout.addWidget(self.tool_list)

        self.open_tool_btn = QPushButton("")
        self.open_tool_btn.clicked.connect(self.open_selected_tool)
        layout.addWidget(self.open_tool_btn)

        self.queue_status_lbl = QLabel("")
        self.queue_status_lbl.setStyleSheet("font-weight: bold; color: blue;")
        self.queue_status_lbl.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.queue_status_lbl)

        self.preview_btn = QPushButton("")
        self.preview_btn.setStyleSheet("background-color: #008CBA; color: white; padding: 8px;")
        self.preview_btn.clicked.connect(self.play_preview)
        layout.addWidget(self.preview_btn)

        self.undo_btn = QPushButton("")
        self.undo_btn.setStyleSheet("background-color: #f44336; color: white; padding: 8px;")
        self.undo_btn.clicked.connect(self.undo_last_action)
        layout.addWidget(self.undo_btn)

        self.process_all_btn = QPushButton("")
        self.process_all_btn.setStyleSheet("background-color: green; color: white; padding: 10px;")
        self.process_all_btn.clicked.connect(self.start_batch_processing)
        layout.addWidget(self.process_all_btn)

        self.update_btn = QPushButton("")
        self.update_btn.setStyleSheet("background-color: #9c27b0; color: white; padding: 10px; font-weight: bold;")
        self.update_btn.clicked.connect(self.check_for_updates)
        layout.addWidget(self.update_btn)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.progress_bar)

        self.stacked_widget.addWidget(self.main_page)

    def setup_trim_page(self):
        self.trim_page = QWidget()
        layout = QVBoxLayout(self.trim_page)

        self.trim_title = QLabel("")
        self.trim_title.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.trim_title)

        self.trim_start_lbl = QLabel("")
        layout.addWidget(self.trim_start_lbl)
        
        self.start_spin = CustomTimeSpinBox()
        self.start_spin.setRange(0, 10000)
        layout.addWidget(self.start_spin)

        self.trim_end_lbl = QLabel("")
        layout.addWidget(self.trim_end_lbl)
        self.end_spin = CustomTimeSpinBox()
        self.end_spin.setRange(0, 10000) 
        self.end_spin.setValue(0)
        layout.addWidget(self.end_spin)

        self.trim_add_btn = QPushButton("")
        self.trim_add_btn.clicked.connect(self.add_trim_to_queue)
        layout.addWidget(self.trim_add_btn)

        self.trim_back_btn = QPushButton("")
        self.trim_back_btn.clicked.connect(self.go_to_main)
        layout.addWidget(self.trim_back_btn)

        self.stacked_widget.addWidget(self.trim_page)

    def setup_mix_page(self):
        self.mix_page = QWidget()
        layout = QVBoxLayout(self.mix_page)

        self.mix_title = QLabel("")
        self.mix_title.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.mix_title)

        self.mix_vol1_lbl = QLabel("")
        layout.addWidget(self.mix_vol1_lbl)
        
        self.vol_spin1 = CustomVolumeSpinBox()
        self.vol_spin1.setRange(0, 200) 
        self.vol_spin1.setValue(100)
        layout.addWidget(self.vol_spin1)

        self.mix_btn2 = QPushButton("")
        self.mix_btn2.clicked.connect(self.select_mix_file)
        layout.addWidget(self.mix_btn2)
        
        self.mix_lbl2 = QLabel("")
        self.mix_lbl2.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.mix_lbl2)

        self.mix_vol2_lbl = QLabel("")
        layout.addWidget(self.mix_vol2_lbl)
        self.vol_spin2 = CustomVolumeSpinBox()
        self.vol_spin2.setRange(0, 200)
        self.vol_spin2.setValue(50) 
        layout.addWidget(self.vol_spin2)

        self.mix_add_btn = QPushButton("")
        self.mix_add_btn.clicked.connect(self.add_mix_to_queue)
        layout.addWidget(self.mix_add_btn)

        self.mix_back_btn = QPushButton("")
        self.mix_back_btn.clicked.connect(self.go_to_main)
        layout.addWidget(self.mix_back_btn)

        self.stacked_widget.addWidget(self.mix_page)

    def setup_merger_page(self):
        self.merger_page = QWidget()
        layout = QVBoxLayout(self.merger_page)

        self.merger_title = QLabel("")
        self.merger_title.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.merger_title)

        self.merger_audio_btn = QPushButton("")
        self.merger_audio_btn.clicked.connect(self.select_merger_audio)
        layout.addWidget(self.merger_audio_btn)

        self.merger_audio_lbl = QLabel("")
        self.merger_audio_lbl.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.merger_audio_lbl)

        layout.addWidget(QLabel("-" * 50))
        
        self.platform_lbl = QLabel("")
        self.platform_lbl.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.platform_lbl)
        self.platform_combo = QComboBox()
        layout.addWidget(self.platform_combo)

        self.fade_cb = QCheckBox("")
        layout.addWidget(self.fade_cb)

        self.filter_lbl = QLabel("")
        self.filter_lbl.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.filter_lbl)
        self.filter_combo = QComboBox()
        layout.addWidget(self.filter_combo)
        
        self.anim_lbl = QLabel("")
        self.anim_lbl.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.anim_lbl)
        self.anim_combo = QComboBox()
        layout.addWidget(self.anim_combo)

        layout.addWidget(QLabel("-" * 50))

        self.merger_add_btn = QPushButton("")
        self.merger_add_btn.clicked.connect(self.add_merger_to_queue)
        layout.addWidget(self.merger_add_btn)

        self.merger_back_btn = QPushButton("")
        self.merger_back_btn.clicked.connect(self.go_to_main)
        layout.addWidget(self.merger_back_btn)

        self.stacked_widget.addWidget(self.merger_page)

    def setup_adv_split_page(self):
        self.adv_split_page = QWidget()
        layout = QVBoxLayout(self.adv_split_page)

        self.adv_split_title = QLabel("")
        self.adv_split_title.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.adv_split_title)

        self.adv_split_inst = QLabel("")
        layout.addWidget(self.adv_split_inst)

        self.scrubber_btn = ScrubberButton("")
        self.scrubber_btn.setStyleSheet("background-color: #ff9800; color: white; padding: 15px; font-size: 16px; font-weight: bold;")
        self.scrubber_btn.key_pressed.connect(self.handle_scrubber_keys)
        layout.addWidget(self.scrubber_btn)

        self.adv_split_mark_start_btn = QPushButton("")
        self.adv_split_mark_start_btn.clicked.connect(self.adv_mark_start)
        layout.addWidget(self.adv_split_mark_start_btn)

        self.adv_split_mark_end_btn = QPushButton("")
        self.adv_split_mark_end_btn.clicked.connect(self.adv_mark_end)
        layout.addWidget(self.adv_split_mark_end_btn)
        
        layout.addWidget(QLabel("-" * 50))

        self.adv_split_quick_btn = QPushButton("")
        self.adv_split_quick_btn.setStyleSheet("background-color: #e91e63; color: white; font-weight: bold;")
        self.adv_split_quick_btn.clicked.connect(self.adv_quick_1s_cut)
        layout.addWidget(self.adv_split_quick_btn)

        self.adv_split_status = QLabel("")
        self.adv_split_status.setStyleSheet("color: darkblue; font-weight: bold; font-size: 14px;")
        self.adv_split_status.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.adv_split_status)

        layout.addWidget(QLabel("-" * 50))

        self.adv_split_add_btn = QPushButton("")
        self.adv_split_add_btn.clicked.connect(self.add_adv_split_to_queue)
        layout.addWidget(self.adv_split_add_btn)

        self.adv_split_back_btn = QPushButton("")
        self.adv_split_back_btn.clicked.connect(self.close_adv_split)
        layout.addWidget(self.adv_split_back_btn)

        self.stacked_widget.addWidget(self.adv_split_page)

    def setup_sfx_page(self):
        self.sfx_page = QWidget()
        layout = QVBoxLayout(self.sfx_page)

        self.sfx_title = QLabel()
        self.sfx_title.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(self.sfx_title)

        self.sfx_load_btn = QPushButton()
        self.sfx_load_btn.clicked.connect(self.load_and_chop_sfx)
        layout.addWidget(self.sfx_load_btn)

        self.sfx_status = QLabel("Status: No SFX loaded")
        self.sfx_status.setStyleSheet("color: blue; font-weight: bold;")
        layout.addWidget(self.sfx_status)

        self.sfx_list = QListWidget()
        layout.addWidget(self.sfx_list)

        self.sfx_play_btn = QPushButton()
        self.sfx_play_btn.clicked.connect(self.play_selected_sfx)
        layout.addWidget(self.sfx_play_btn)

        layout.addWidget(QLabel("-" * 50))

        self.sfx_scrubber_btn = ScrubberButton("Position: 0.0 sec (Press Arrow Keys)")
        self.sfx_scrubber_btn.setStyleSheet("background-color: #ff9800; color: white; padding: 15px; font-size: 14px;")
        self.sfx_scrubber_btn.key_pressed.connect(self.handle_sfx_scrubber)
        layout.addWidget(self.sfx_scrubber_btn)

        self.sfx_lock_btn = QPushButton()
        self.sfx_lock_btn.setStyleSheet("background-color: #4CAF50; color: white; padding: 10px; font-weight: bold;")
        self.sfx_lock_btn.clicked.connect(self.lock_sfx_to_queue)
        layout.addWidget(self.sfx_lock_btn)

        layout.addWidget(QLabel("-" * 50))

        self.sfx_back_btn = QPushButton()
        self.sfx_back_btn.clicked.connect(self.go_to_main)
        layout.addWidget(self.sfx_back_btn)

        self.stacked_widget.addWidget(self.sfx_page)

    # --- Advance Split Logics ---
    def load_audio_for_split(self):
        try:
            if getattr(self, 'split_audio_clip', None) is not None:
                self.split_audio_clip.close()
            
            is_video = self.main_file_path.lower().endswith(('.mp4', '.mkv', '.avi', '.mov'))
            is_image = self.main_file_path.lower().endswith(('.jpg', '.jpeg', '.png'))
            
            if is_image:
                QMessageBox.warning(self, "Error", "Advance Split tool does not support images!")
                self.go_to_main()
                return False

            temp_clip = VideoFileClip(self.main_file_path) if is_video else AudioFileClip(self.main_file_path)
            self.split_audio_clip = temp_clip.audio if is_video else temp_clip
            self.current_pos = 0.0
            self.split_start_mark = None
            self.split_end_mark = None
            
            self.update_scrubber_text()
            msg = "File Loaded. Ready to scrub." if self.current_lang == "English" else "फाइल लोड हो गई है। बटन पर एरो कीज़ (Arrow Keys) का इस्तेमाल करें।"
            self.adv_split_status.setText(msg)
            return True
        except Exception as e:
            QMessageBox.critical(self, "Error Loading", str(e))
            self.go_to_main()
            return False

    def update_scrubber_text(self):
        text = self.get_text("adv_split_scrubber").replace("{pos}", f"{self.current_pos:.1f}")
        self.scrubber_btn.setText(text)
        self.scrubber_btn.setAccessibleName(text) 

    def handle_scrubber_keys(self, event):
        if self.split_audio_clip is None: return
        
        shift_pressed = bool(event.modifiers() & Qt.ShiftModifier)
        
        if event.key() == Qt.Key_Up:
            self.current_pos += 60.0
        elif event.key() == Qt.Key_Down:
            self.current_pos -= 60.0
        elif event.key() == Qt.Key_Right:
            self.current_pos += 0.1 if shift_pressed else 1.0
        elif event.key() == Qt.Key_Left:
            self.current_pos -= 0.1 if shift_pressed else 1.0
            
        self.current_pos = max(0.0, min(self.current_pos, self.split_audio_clip.duration))
        self.update_scrubber_text()
        self.play_scrub_audio()

    def play_scrub_audio(self):
        try:
            start = self.current_pos
            end = min(self.current_pos + 1.0, self.split_audio_clip.duration)
            if start >= end: return
            
            sub = self.split_audio_clip.subclip(start, end)
            temp_wav = os.path.join(tempfile.gettempdir(), "smart_scrub_temp.wav")
            sub.write_audiofile(temp_wav, fps=22050, logger=None)
            
            sound = pygame.mixer.Sound(temp_wav)
            sound.play()
        except Exception as e:
            print(f"Scrub Playback Error: {e}")

    def adv_mark_start(self):
        self.split_start_mark = round(self.current_pos, 1)
        msg = f"Start Marked at {self.split_start_mark}s" if self.current_lang == "English" else f"शुरुआत (Start) {self.split_start_mark} सेकंड पर मार्क हो गई।"
        self.adv_split_status.setText(msg)
        self.adv_split_status.setFocus()

    def adv_mark_end(self):
        self.split_end_mark = round(self.current_pos, 1)
        msg = f"End Marked at {self.split_end_mark}s" if self.current_lang == "English" else f"अंत (End) {self.split_end_mark} सेकंड पर मार्क हो गया।"
        self.adv_split_status.setText(msg)
        self.adv_split_status.setFocus()

    def adv_quick_1s_cut(self):
        start = round(self.current_pos, 1)
        end = start + 1.0
        self.task_queue.append({
            'type': 'middle_cut',
            'start_time': start,
            'end_time': end
        })
        msg = f"Quick 1-sec cut added at {start}s" if self.current_lang == "English" else f"{start} सेकंड से 1-सेकंड का कट कतार में जुड़ गया।"
        QMessageBox.information(self, "Added", msg)
        self.update_queue_status()
        self.close_adv_split()

    def add_adv_split_to_queue(self):
        if self.split_start_mark is None or self.split_end_mark is None:
            msg = "Please mark both Start and End!" if self.current_lang == "English" else "कृपया शुरुआत (Start) और अंत (End) दोनों मार्क करें!"
            QMessageBox.warning(self, "Error", msg)
            return
            
        if self.split_start_mark >= self.split_end_mark:
            msg = "Start time must be less than End time!" if self.current_lang == "English" else "Start का समय End से कम होना चाहिए!"
            QMessageBox.warning(self, "Error", msg)
            return

        self.task_queue.append({
            'type': 'middle_cut',
            'start_time': self.split_start_mark,
            'end_time': self.split_end_mark
        })
        msg = "Cut added to queue!" if self.current_lang == "English" else "कट कतार (Queue) में जुड़ गया!"
        QMessageBox.information(self, "Success", msg)
        self.update_queue_status()
        self.close_adv_split()

    def close_adv_split(self):
        if self.split_audio_clip is not None:
            self.split_audio_clip.close()
            self.split_audio_clip = None
        self.go_to_main()

    # --- SFX Tool Logics ---
    def load_and_chop_sfx(self):
        dialog_title = "Select SFX Audio" if self.current_lang == "English" else "साउंड इफ़ेक्ट ऑडियो चुनें"
        file, _ = QFileDialog.getOpenFileName(self, dialog_title, "", "Audio (*.mp3 *.wav *.m4a)")
        
        if file:
            self.sfx_status.setText("Processing silences, please wait..." if self.current_lang == "English" else "सन्नाटा पहचाना जा रहा है, कृपया प्रतीक्षा करें...")
            self.sfx_status.repaint()
            
            try:
                temp_clip = AudioFileClip(file)
                temp_wav = os.path.join(tempfile.gettempdir(), "temp_convert_sfx.wav")
                temp_clip.write_audiofile(temp_wav, logger=None)
                temp_clip.close()

                sound = AudioSegment.from_wav(temp_wav)
                
                chunks = split_on_silence(sound, min_silence_len=500, silence_thresh=sound.dBFS-16, keep_silence=250)
                
                self.sfx_list.clear()
                self.sfx_chopped_files.clear()
                
                for i, chunk in enumerate(chunks):
                    chunk_path = os.path.join(tempfile.gettempdir(), f"sfx_chunk_{i}.wav")
                    chunk.export(chunk_path, format="wav")
                    self.sfx_chopped_files.append(chunk_path)
                    item_name = f"Effect {i+1}" if self.current_lang == "English" else f"इफ़ेक्ट {i+1}"
                    self.sfx_list.addItem(item_name)
                    
                msg = f"Found {len(chunks)} effects!" if self.current_lang == "English" else f"{len(chunks)} इफ़ेक्ट मिल गए!"
                self.sfx_status.setText(msg)
                self.sfx_list.setFocus()
                
            except Exception as e:
                QMessageBox.critical(self, "Error", str(e))
                self.sfx_status.setText("Error loading SFX")

    def play_selected_sfx(self):
        row = self.sfx_list.currentRow()
        if row != -1:
            sound = pygame.mixer.Sound(self.sfx_chopped_files[row])
            sound.play()

    def handle_sfx_scrubber(self, event):
        shift_pressed = bool(event.modifiers() & Qt.ShiftModifier)
        if not hasattr(self, 'current_pos'): self.current_pos = 0.0
        
        if event.key() == Qt.Key_Up: self.current_pos += 60.0
        elif event.key() == Qt.Key_Down: self.current_pos -= 60.0
        elif event.key() == Qt.Key_Right: self.current_pos += 0.1 if shift_pressed else 1.0
        elif event.key() == Qt.Key_Left: self.current_pos -= 0.1 if shift_pressed else 1.0
            
        self.current_pos = max(0.0, self.current_pos)
        
        pos_text = f"Position: {self.current_pos:.1f} sec" if self.current_lang == "English" else f"पोजीशन: {self.current_pos:.1f} सेकंड"
        self.sfx_scrubber_btn.setText(pos_text)
        self.sfx_scrubber_btn.setAccessibleName(pos_text)

        if getattr(self, 'main_file_path', None):
            try:
                temp_clip = AudioFileClip(self.main_file_path).subclip(self.current_pos, self.current_pos + 1.0)
                temp_wav = os.path.join(tempfile.gettempdir(), "sfx_main_scrub.wav")
                temp_clip.write_audiofile(temp_wav, fps=22050, logger=None)
                pygame.mixer.Sound(temp_wav).play()
            except Exception: pass

    def lock_sfx_to_queue(self):
        row = self.sfx_list.currentRow()
        if row == -1:
            QMessageBox.warning(self, "Select Effect", "Please select an effect from the list first!")
            return
            
        if not hasattr(self, 'current_pos'): self.current_pos = 0.0
        
        self.task_queue.append({
            'type': 'sfx_overlay',
            'sfx_path': self.sfx_chopped_files[row],
            'start_time': self.current_pos
        })
        
        msg = f"Effect {row+1} locked at {self.current_pos}s!" if self.current_lang == "English" else f"इफ़ेक्ट {row+1}, वीडियो में {self.current_pos} सेकंड पर लॉक हो गया!"
        QMessageBox.information(self, "Locked", msg)
        self.update_queue_status()

    # --- Existing Logics ---
    def select_main_file(self):
        dialog_title = "Select File" if self.current_lang == "English" else "फाइल चुनें"
        file, _ = QFileDialog.getOpenFileName(self, dialog_title, "", "Media (*.mp3 *.wav *.mp4 *.mkv *.avi *.jpg *.jpeg *.png)")
        if file:
            self.main_file_path = file
            file_name = os.path.basename(file)
            self.main_file_lbl.setText(f"{file_name}")
            self.main_file_lbl.setStyleSheet("color: darkgreen; font-weight: bold;")
            self.task_queue.clear()
            self.update_queue_status()
            self.tool_list.setFocus()

    def select_mix_file(self):
        dialog_title = "Select Background" if self.current_lang == "English" else "बैकग्राउंड चुनें"
        file, _ = QFileDialog.getOpenFileName(self, dialog_title, "", "Audio (*.mp3 *.wav)")
        if file:
            self.mix_path2 = file
            self.mix_lbl2.setText(os.path.basename(file))

    def select_merger_audio(self):
        dialog_title = "Select Audio" if self.current_lang == "English" else "ऑडियो चुनें"
        file, _ = QFileDialog.getOpenFileName(self, dialog_title, "", "Audio (*.mp3 *.wav)")
        if file:
            self.merger_audio_path = file
            self.merger_audio_lbl.setText(os.path.basename(file))

    def open_selected_tool(self):
        if not self.main_file_path:
            QMessageBox.warning(self, "Error", "Select Main File first!")
            return
        row = self.tool_list.currentRow()
        if row == -1: return
        
        if row == 0:
            self.stacked_widget.setCurrentWidget(self.trim_page)
            self.trim_title.setFocus()
        elif row == 1:
            self.stacked_widget.setCurrentWidget(self.mix_page)
            self.mix_btn2.setFocus()
        elif row == 2:
            self.stacked_widget.setCurrentWidget(self.merger_page)
            self.merger_audio_btn.setFocus()
        elif row == 3: 
            if self.load_audio_for_split():
                self.stacked_widget.setCurrentWidget(self.adv_split_page)
                self.scrubber_btn.setFocus()
        elif row == 4: 
            self.current_pos = 0.0
            self.stacked_widget.setCurrentWidget(self.sfx_page)
            self.sfx_load_btn.setFocus()

    def go_to_main(self):
        self.stacked_widget.setCurrentWidget(self.main_page)
        self.tool_list.setFocus()

    def add_trim_to_queue(self):
        self.task_queue.append({
            'type': 'trim',
            'start_time': self.start_spin.value(),
            'end_time': self.end_spin.value()
        })
        self.update_queue_status()
        self.go_to_main()

    def add_mix_to_queue(self):
        if not self.mix_path2: return
        self.task_queue.append({
            'type': 'mix',
            'vol1': self.vol_spin1.value(),
            'path2': self.mix_path2,
            'vol2': self.vol_spin2.value()
        })
        self.update_queue_status()
        self.go_to_main()

    def add_merger_to_queue(self):
        if not self.merger_audio_path: return
        self.task_queue.append({
            'type': 'replace_audio',
            'audio_path': self.merger_audio_path,
            'platform': self.platform_combo.currentData(),
            'apply_fade': self.fade_cb.isChecked(),
            'filter_type': self.filter_combo.currentData(),
            'anim_type': self.anim_combo.currentData()
        })
        self.update_queue_status()
        self.go_to_main()

    def update_queue_status(self):
        self.queue_status_lbl.setText(self.get_text("queue_status").replace("{count}", str(len(self.task_queue))))

    def undo_last_action(self):
        if len(self.task_queue) > 0:
            self.task_queue.pop()
            self.update_queue_status()
            QMessageBox.information(self, "Undo", self.get_text("undo_msg"))
            self.tool_list.setFocus()
        else:
            msg = "No effects to undo." if self.current_lang == "English" else "अनडू करने के लिए कोई इफ़ेक्ट नहीं है।"
            QMessageBox.warning(self, "Undo", msg)

    def play_preview(self):
        if not self.main_file_path: 
            return

        if len(self.task_queue) == 0:
            self.open_in_default_player(self.main_file_path)
            return

        ext = ".mp4" if self.main_file_path.lower().endswith(('.mp4', '.mkv', '.avi', '.jpg', '.jpeg', '.png')) else ".mp3"
        self.temp_preview_path = os.path.join(tempfile.gettempdir(), f"smart_editor_preview{ext}")
        
        self.process_all_btn.setEnabled(False)
        self.preview_btn.setEnabled(False)
        self.undo_btn.setEnabled(False)
        self.update_btn.setEnabled(False)
        
        self.is_previewing = True
        self.queue_status_lbl.setText(self.get_text("previewing_msg"))
        self.progress_bar.setValue(0)
        
        self.worker = PipelineWorkerThread(self.main_file_path, self.temp_preview_path, self.task_queue, self.current_lang)
        self.worker.progress.connect(self.on_progress)
        self.worker.progress_val.connect(self.progress_bar.setValue)
        self.worker.finished.connect(self.on_finished)
        self.worker.error.connect(self.on_error)
        self.worker.start()

    def open_in_default_player(self, file_path):
        if os.name == 'nt':
            os.startfile(file_path)
        elif sys.platform == 'darwin':
            subprocess.call(['open', file_path])
        else:
            subprocess.call(['xdg-open', file_path])

    def start_batch_processing(self):
        if not self.main_file_path or len(self.task_queue) == 0: return
        
        ext = "*.mp4" if self.main_file_path.lower().endswith(('.mp4', '.mkv', '.avi', '.jpg', '.jpeg', '.png')) else "*.mp3"
        save_path, _ = QFileDialog.getSaveFileName(self, "Save File", "", f"Media ({ext})")
        
        if save_path:
            self.is_previewing = False
            self.process_all_btn.setEnabled(False)
            self.preview_btn.setEnabled(False)
            self.undo_btn.setEnabled(False)
            self.update_btn.setEnabled(False)
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("%p%") 
            self.progress_bar.setFocus()
            
            self.worker = PipelineWorkerThread(self.main_file_path, save_path, self.task_queue, self.current_lang)
            self.worker.progress.connect(self.on_progress)
            self.worker.progress_val.connect(self.progress_bar.setValue)
            self.worker.finished.connect(self.on_finished)
            self.worker.error.connect(self.on_error)
            self.worker.start()

    def on_progress(self, msg):
        self.queue_status_lbl.setText(msg)
        self.progress_bar.setFormat(f"{msg} - %p%")

    def on_finished(self, msg):
        self.progress_bar.setValue(100)
        self.progress_bar.setFormat("%p%")
        
        if self.is_previewing:
            self.is_previewing = False
            self.process_all_btn.setEnabled(True)
            self.preview_btn.setEnabled(True)
            self.undo_btn.setEnabled(True)
            self.update_btn.setEnabled(True)
            self.update_queue_status()
            self.open_in_default_player(self.temp_preview_path)
        else:
            QMessageBox.information(self, "Success", msg)
            self.task_queue.clear()
            self.update_queue_status()
            self.process_all_btn.setEnabled(True)
            self.preview_btn.setEnabled(True)
            self.undo_btn.setEnabled(True)
            self.update_btn.setEnabled(True)

    def on_error(self, err_msg):
        QMessageBox.critical(self, "Error", err_msg)
        self.process_all_btn.setEnabled(True)
        self.preview_btn.setEnabled(True)
        self.undo_btn.setEnabled(True)
        self.update_btn.setEnabled(True)
        self.progress_bar.setFormat("%p%")

if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = SmartEditorApp()
    window.show()
    sys.exit(app.exec_())