import os
import re
import time
import json
import random
import threading
import queue as q
import requests
from bs4 import BeautifulSoup
from gtts import gTTS
import customtkinter as ctk
import pygame

# --- Cấu hình thư mục ---
AUDIO_DIR = r"C:\Study\DSA\LearnEnglish\audio"
os.makedirs(AUDIO_DIR, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8"
}

# ==========================================
# 1. MODELS
# ==========================================
class WordItem:
    def __init__(self, word, phonetic, meaning, correct_streak=-1, is_mastered=False):
        self.word = word.strip()
        self.phonetic = phonetic.strip()
        
        match = re.match(r'^(\(.*?\))\s*(.*)', meaning.strip())
        if match:
            self.pos = match.group(1)
            self.meaning = match.group(2)
        else:
            self.pos = ""
            self.meaning = meaning.strip()
            
        self.correct_streak = correct_streak  # -1: Preview, 0: MC (EN->VN), 1: MC (VN->EN), 2: Type EN
        self.is_mastered = is_mastered

    @property
    def full_meaning(self):
        return f"{self.pos} {self.meaning}".strip() if self.pos else self.meaning

    def to_dict(self):
        return {
            "word": self.word,
            "phonetic": self.phonetic,
            "meaning": self.full_meaning,
            "correct_streak": self.correct_streak,
            "is_mastered": self.is_mastered
        }

# ==========================================
# 2. AUDIO DOWNLOADER
# ==========================================
def get_audio_path(word):
    safe_word = word.replace(" ", "_").replace("-", "_")
    return os.path.join(AUDIO_DIR, f"{safe_word}.mp3")

def fetch_oxford_audio(word_part, temp_path):
    # Lấy 1 từ đơn (không có dấu cách hay gạch ngang)
    search_word = word_part.lower()
    url = f"https://www.oxfordlearnersdictionaries.com/definition/english/{search_word}"
    try:
        res = requests.get(url, headers=HEADERS, timeout=10)
        if res.status_code == 200:
            soup = BeautifulSoup(res.text, 'html.parser')
            # Ưu tiên giọng UK trước
            audio_div = soup.find('div', class_='sound audio_play_button pron-uk icon-audio')
            # Fallback sang giọng US nếu UK không có
            if not audio_div:
                audio_div = soup.find('div', class_='sound audio_play_button pron-us icon-audio')
                
            if audio_div and 'data-src-mp3' in audio_div.attrs:
                audio_url = audio_div['data-src-mp3']
                audio_data = requests.get(audio_url, headers=HEADERS, timeout=10)
                with open(temp_path, 'wb') as f:
                    f.write(audio_data.content)
                return True
    except Exception:
        pass
    return False

def download_audio(word):
    """Trả về LIST các file mp3 cần phát theo thứ tự"""
    full_path = get_audio_path(word)
    
    # Nếu file toàn cụm đã tồn tại (do fallback Google từ trước)
    if os.path.exists(full_path):
        return [full_path]

    is_phrase = " " in word or "-" in word
    
    # --- Ưu tiên 1: Lấy từ OXFORD ---
    if is_phrase:
        # Tách cụm thành các từ đơn
        parts = [p.strip() for p in re.split(r'[\s\-]+', word) if p.strip()]
        part_paths = []
        success_all = True
        
        for part in parts:
            part_safe = part.replace(" ", "_").replace("-", "_")
            part_path = os.path.join(AUDIO_DIR, f"{part_safe}.mp3")
            
            if os.path.exists(part_path):
                part_paths.append(part_path)
            elif fetch_oxford_audio(part, part_path):
                part_paths.append(part_path)
            else:
                success_all = False
                break
                
        if success_all:
            print(f"[SUCCESS] {word} (Oxford - Phát nối tiếp {len(parts)} từ)")
            return part_paths
            
    else:
        # Xử lý 1 từ đơn độc lập
        if fetch_oxford_audio(word, full_path):
            print(f"[SUCCESS] {word} (Oxford)")
            return [full_path]

    # --- Fallback 1: GOOGLE DIRECT (Link ẩn) cho toàn bộ từ/cụm từ ---
    try:
        encoded_word = word.replace(" ", "%20")
        url = f"https://translate.google.com/translate_tts?ie=UTF-8&q={encoded_word}&tl=en&client=tw-ob"
        res = requests.get(url, timeout=10)
        if res.status_code == 200:
            with open(full_path, 'wb') as f:
                f.write(res.content)
            print(f"[SUCCESS] {word} (Google TTS Direct)")
            return [full_path]
    except Exception as e:
        print(f"[ERROR] {word} - Failed Google TTS Direct: {e}")

    # --- Fallback 2: gTTS (Thư viện) ---
    try:
        tts = gTTS(text=word, lang='en')
        tts.save(full_path)
        print(f"[SUCCESS] {word} (gTTS)")
        return [full_path]
    except Exception as e:
        print(f"[ERROR] {word} - Failed gTTS: {e}")
        return []

# ==========================================
# 3. SCHEDULER
# ==========================================
class LearningScheduler:
    def __init__(self, word_items):
        self.original_words = list(word_items)
        
        self.unseen_words = [w for w in self.original_words if w.correct_streak == -1 and not w.is_mastered]
        self.active_queue = [w for w in self.original_words if w.correct_streak >= 0 and not w.is_mastered]
        self.preview_queue = []
        
        self.stats = {"correct": 0, "wrong": 0}
        self.is_random = False

    def get_next(self):
        if self.preview_queue:
            return self.preview_queue[0]
            
        if len(self.active_queue) < 3 and self.unseen_words:
            batch_size = min(3, len(self.unseen_words))
            self.preview_queue = [self.unseen_words.pop(0) for _ in range(batch_size)]
            return self.preview_queue[0]
            
        if self.active_queue:
            return self.active_queue[0]
            
        return None

    def process_preview_next(self):
        if self.preview_queue:
            word = self.preview_queue.pop(0)
            word.correct_streak = 0 
            self.active_queue.append(word)

    def process_answer(self, is_correct):
        if not self.active_queue: return
        current_word = self.active_queue.pop(0)

        if is_correct:
            self.stats["correct"] += 1
            current_word.correct_streak += 1
            
            if current_word.correct_streak == 1:
                self._insert_to_queue(current_word, min_idx=2, max_idx=4)
            elif current_word.correct_streak == 2:
                self._insert_to_queue(current_word, min_idx=2, max_idx=4)
            else:
                current_word.is_mastered = True
        else:
            self.stats["wrong"] += 1
            self._insert_to_queue(current_word, min_idx=2, max_idx=4)

    def skip_word(self):
        if self.preview_queue:
            word = self.preview_queue.pop(0)
            self.preview_queue.append(word)
        elif self.active_queue:
            word = self.active_queue.pop(0)
            self.active_queue.append(word)

    def _insert_to_queue(self, word, min_idx, max_idx):
        if not self.active_queue:
            self.active_queue.append(word)
        else:
            insert_idx = random.randint(min_idx, max_idx)
            if insert_idx >= len(self.active_queue):
                self.active_queue.append(word)
            else:
                self.active_queue.insert(insert_idx, word)

    def set_random(self):
        self.is_random = True
        random.shuffle(self.unseen_words)
        random.shuffle(self.active_queue)

    def set_in_order(self):
        self.is_random = False
        unseen_original = [w.word for w in self.original_words if w.correct_streak == -1 and not w.is_mastered]
        try:
            self.unseen_words.sort(key=lambda x: unseen_original.index(x.word))
        except ValueError:
            pass

    def get_progress(self):
        total = len(self.original_words)
        mastered = sum(1 for w in self.original_words if w.is_mastered)
        return mastered, total


# ==========================================
# 4. APP UI
# ==========================================
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

class VocabApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("English Vocab Mastery")
        self.geometry("900x650")
        self.minsize(800, 600)
        
        pygame.mixer.init()

        self.scheduler = None
        self.current_word = None
        self.auto_replay = True
        self.replay_job = None
        self.msg_queue = q.Queue()
        
        self.hint_count = 0
        self.waiting_for_next = False  
        
        self.setup_ui()
        self.bind_hotkeys()
        self.check_ui_queue()

    def setup_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self.top_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.top_frame.grid(row=0, column=0, padx=20, pady=10, sticky="ew")
        
        self.lbl_progress = ctk.CTkLabel(self.top_frame, text="Progress: 0/0", font=("Segoe UI", 14, "bold"))
        self.lbl_progress.pack(side="left")
        
        self.progress_bar = ctk.CTkProgressBar(self.top_frame, progress_color="#00A8E8")
        self.progress_bar.pack(side="left", fill="x", expand=True, padx=20)
        self.progress_bar.set(0)
        
        self.lbl_stats = ctk.CTkLabel(self.top_frame, text="Correct: 0 | Wrong: 0", font=("Segoe UI", 14), text_color="#00A8E8")
        self.lbl_stats.pack(side="right")

        self.settings_frame = ctk.CTkFrame(self)
        self.settings_frame.grid(row=1, column=0, padx=20, pady=5, sticky="ew")
        
        self.btn_import = ctk.CTkButton(self.settings_frame, text="Load TXT", command=self.load_file, width=100)
        self.btn_import.pack(side="left", padx=5, pady=10)

        self.btn_save = ctk.CTkButton(self.settings_frame, text="Save JSON", command=self.save_progress, width=100, fg_color="#2E8B57", hover_color="#277549")
        self.btn_save.pack(side="left", padx=5, pady=10)
        
        self.btn_order = ctk.CTkButton(self.settings_frame, text="Learn In Order", command=self.cmd_learn_in_order, width=120, fg_color="#4682B4")
        self.btn_order.pack(side="left", padx=5)

        self.btn_random = ctk.CTkButton(self.settings_frame, text="Sort Random", command=self.cmd_sort_random, width=120, fg_color="#4682B4")
        self.btn_random.pack(side="left", padx=5)
        
        self.switch_auto_replay = ctk.CTkSwitch(self.settings_frame, text="Auto Replay (4s)", command=self.toggle_auto_replay)
        self.switch_auto_replay.pack(side="left", padx=15)
        self.switch_auto_replay.select()
        
        self.lbl_download = ctk.CTkLabel(self.settings_frame, text="", text_color="#FFD700")
        self.lbl_download.pack(side="right", padx=10)

        self.study_frame = ctk.CTkFrame(self, fg_color="#1E2229", corner_radius=15)
        self.study_frame.grid(row=2, column=0, padx=20, pady=10, sticky="nsew")
        self.study_frame.grid_columnconfigure(0, weight=1)
        self.study_frame.grid_rowconfigure(5, weight=1)

        self.lbl_pos = ctk.CTkLabel(self.study_frame, text="", font=("Segoe UI", 20, "italic"), text_color="#00D2FF")
        self.lbl_pos.grid(row=0, column=0, pady=(10, 0))

        self.lbl_meaning = ctk.CTkLabel(self.study_frame, text="Import file txt để bắt đầu", font=("Segoe UI", 40, "bold"), wraplength=700)
        self.lbl_meaning.grid(row=1, column=0, pady=10)

        self.lbl_phonetic = ctk.CTkLabel(self.study_frame, text="", font=("Segoe UI", 24), text_color="#A0AAB5")
        self.lbl_phonetic.grid(row=2, column=0, pady=5)

        self.mc_frame = ctk.CTkFrame(self.study_frame, fg_color="transparent")
        self.mc_frame.grid(row=3, column=0, pady=10)
        self.mc_buttons = []
        for i in range(4):
            btn = ctk.CTkButton(self.mc_frame, text="", font=("Segoe UI", 18), width=350, height=50, fg_color="#343638", hover_color="#4A4D50")
            btn.grid(row=i//2, column=i%2, padx=10, pady=10)
            self.mc_buttons.append(btn)
        self.mc_frame.grid_remove()

        self.entry_answer = ctk.CTkEntry(self.study_frame, font=("Segoe UI", 28), width=400, justify="center", height=50)
        self.entry_answer.grid(row=3, column=0, pady=30)
        self.entry_answer.configure(state="disabled")

        self.lbl_feedback = ctk.CTkLabel(self.study_frame, text="", font=("Segoe UI", 18, "bold"))
        self.lbl_feedback.grid(row=4, column=0)

        self.control_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.control_frame.grid(row=3, column=0, padx=20, pady=20, sticky="ew")
        self.control_frame.grid_columnconfigure((0,1,2,3,4), weight=1)

        self.btn_replay = ctk.CTkButton(self.control_frame, text="Replay (Ctrl+R)", command=self.play_audio, fg_color="#3A3F47", height=40)
        self.btn_replay.grid(row=0, column=0, padx=5)

        self.btn_hint = ctk.CTkButton(self.control_frame, text="Hint (Esc)", command=self.cmd_hint, fg_color="#B8860B", hover_color="#916A08", height=40)
        self.btn_hint.grid(row=0, column=1, padx=5)

        self.btn_submit = ctk.CTkButton(self.control_frame, text="Submit (Enter)", command=self.submit_answer, height=40)
        self.btn_submit.grid(row=0, column=2, padx=5)

        self.btn_skip = ctk.CTkButton(self.control_frame, text="Skip (Ctrl+S)", command=self.cmd_skip, fg_color="#3A3F47", height=40)
        self.btn_skip.grid(row=0, column=3, padx=5)
        
        self.btn_next = ctk.CTkButton(self.control_frame, text="Next (Enter)", command=self.cmd_next, fg_color="#2E8B57", hover_color="#277549", height=40)
        self.btn_next.grid(row=0, column=4, padx=5)

    def bind_hotkeys(self):
        self.bind("<Return>", self.handle_enter)
        self.bind("<Control-r>", lambda e: self.play_audio())
        self.bind("<Control-R>", lambda e: self.play_audio())
        self.bind("<Control-s>", lambda e: self.cmd_skip())
        self.bind("<Control-S>", lambda e: self.cmd_skip())
        self.bind("<Escape>", lambda e: self.cmd_hint())
        
        self.bind("1", lambda e: self.handle_mc_hotkey(0))
        self.bind("2", lambda e: self.handle_mc_hotkey(1))
        self.bind("3", lambda e: self.handle_mc_hotkey(2))
        self.bind("4", lambda e: self.handle_mc_hotkey(3))
        self.bind("<KP_1>", lambda e: self.handle_mc_hotkey(0))
        self.bind("<KP_2>", lambda e: self.handle_mc_hotkey(1))
        self.bind("<KP_3>", lambda e: self.handle_mc_hotkey(2))
        self.bind("<KP_4>", lambda e: self.handle_mc_hotkey(3))

    def handle_enter(self, event=None):
        if self.current_word and self.current_word.correct_streak == -1:
            self.cmd_next()
        elif self.waiting_for_next:
            self.cmd_next()
        else:
            if self.current_word and self.current_word.correct_streak == 2:
                self.submit_answer()

    def handle_mc_hotkey(self, index):
        if not self.current_word or self.waiting_for_next:
            return
            
        if self.current_word.correct_streak == 0 or self.current_word.correct_streak == 1:
            if index < len(self.mc_buttons):
                btn = self.mc_buttons[index]
                if btn.winfo_ismapped() and btn.cget("state") == "normal":
                    mode = 0 if self.current_word.correct_streak == 0 else 1
                    real_text = btn.cget("text")[3:]
                    self.check_mc_answer(btn, real_text, mode)

    def toggle_auto_replay(self):
        self.auto_replay = self.switch_auto_replay.get() == 1

    def cmd_sort_random(self):
        if self.scheduler:
            self.scheduler.set_random()
            self.next_word()

    def cmd_learn_in_order(self):
        if self.scheduler:
            self.scheduler.set_in_order()
            self.next_word()

    def cmd_hint(self):
        if not self.current_word or self.waiting_for_next:
            return
            
        streak = self.current_word.correct_streak
        if streak == -1: return

        if streak == 0:
            word = self.current_word.full_meaning
        else:
            word = self.current_word.word
            
        if self.hint_count < len(word):
            self.hint_count += 1
            while self.hint_count < len(word) and word[self.hint_count - 1] == ' ':
                self.hint_count += 1
                
        display_chars = []
        for i, char in enumerate(word):
            if char == ' ':
                display_chars.append(' ')
            elif i < self.hint_count:
                display_chars.append(char)
            else:
                display_chars.append('_')
                
        hint_str = " ".join(display_chars)
        self.lbl_feedback.configure(text=hint_str, text_color="#FFD700")

    def cmd_next(self):
        if not self.current_word: return
        
        if self.current_word.correct_streak == -1:
            self.cancel_replay()
            self.scheduler.process_preview_next()
            self.next_word()
        elif self.waiting_for_next:
            self.next_word()

    def save_progress(self):
        if not self.scheduler: return
        data = [w.to_dict() for w in self.scheduler.original_words]
        filepath = ctk.filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON Files", "*.json")])
        if filepath:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
            self.msg_queue.put({"type": "info", "text": "Đã lưu tiến độ!"})

    def load_file(self):
        file_path = ctk.filedialog.askopenfilename(filetypes=[("Text/JSON Files", "*.txt *.json")])
        if not file_path: return
        
        words = []
        try:
            if file_path.endswith('.json'):
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    for item in data:
                        words.append(WordItem(item['word'], item['phonetic'], item['meaning'], item.get('correct_streak', -1), item.get('is_mastered', False)))
            else:
                with open(file_path, 'r', encoding='utf-8') as f:
                    for line in f:
                        parts = line.strip().split('\t')
                        if len(parts) >= 3:
                            words.append(WordItem(parts[0], parts[1], parts[2]))
            
            if not words: return
            self.scheduler = LearningScheduler(words)
            self.lbl_meaning.configure(text=f"Đã tải {len(words)} từ. Bắt đầu học!", text_color="white")
            
            threading.Thread(target=self.prefetch_audios, args=(words,), daemon=True).start()
            self.next_word()
            
        except Exception as e:
            self.lbl_meaning.configure(text="Lỗi đọc file!", text_color="red")

    def prefetch_audios(self, words):
        total = len(words)
        for i, w in enumerate(words, 1):
            self.msg_queue.put({"type": "progress", "text": f"Đang tải audio... ({i}/{total})"})
            download_audio(w.word)
        self.msg_queue.put({"type": "progress", "text": "Tải audio hoàn tất!"})

    def check_ui_queue(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                if msg["type"] in ["progress", "info"]:
                    self.lbl_download.configure(text=msg["text"])
                    if "hoàn tất" in msg["text"] or "lưu" in msg["text"]:
                        self.after(3000, lambda: self.lbl_download.configure(text=""))
        except q.Empty:
            pass
        self.after(100, self.check_ui_queue)

    def update_stats(self):
        if not self.scheduler: return
        m, t = self.scheduler.get_progress()
        self.lbl_progress.configure(text=f"Progress: {m}/{t} Mastered")
        self.progress_bar.set(m / t if t > 0 else 0)
        self.lbl_stats.configure(text=f"Correct: {self.scheduler.stats['correct']} | Wrong: {self.scheduler.stats['wrong']}")

    def setup_mc_options(self, mode):
        all_words = self.scheduler.original_words
        valid_distractors = [w for w in all_words if w.word != self.current_word.word]
        num_distractors = min(3, len(valid_distractors))
        distractors = random.sample(valid_distractors, num_distractors)
        
        options = [self.current_word] + distractors
        random.shuffle(options)
        
        for i, btn in enumerate(self.mc_buttons):
            if i < len(options):
                btn.grid()
                opt_word = options[i]
                text = opt_word.full_meaning if mode == 0 else opt_word.word
                
                display_text = f"{i+1}. {text}"
                btn.configure(text=display_text, state="normal", fg_color="#343638", text_color="white")
                btn.configure(command=lambda b=btn, t=text: self.check_mc_answer(b, t, mode))
            else:
                btn.grid_remove()

    def check_mc_answer(self, clicked_btn, selected_text, mode):
        if self.waiting_for_next: return
        
        for btn in self.mc_buttons:
            btn.configure(state="disabled")
            
        correct_text = self.current_word.full_meaning if mode == 0 else self.current_word.word
        
        self.play_audio()  
        self.cancel_replay()
        
        if selected_text == correct_text:
            clicked_btn.configure(fg_color="#1E4620", text_color="#4CAF50")
            self.lbl_feedback.configure(text="Tuyệt vời!", text_color="#4CAF50")
            self.scheduler.process_answer(is_correct=True)
            self.after(2000, self.next_word)
        else:
            clicked_btn.configure(fg_color="#4A1919", text_color="#FF5252")
            for btn in self.mc_buttons:
                if btn.cget("text")[3:] == correct_text:
                    btn.configure(fg_color="#1E4620", text_color="#4CAF50")
                    break
            self.lbl_feedback.configure(text=f"Sai rồi! Đáp án: {correct_text}", text_color="#FF5252")
            self.scheduler.process_answer(is_correct=False)
            self.waiting_for_next = True

    def next_word(self):
        self.cancel_replay()
        self.update_stats()
        self.hint_count = 0 
        self.waiting_for_next = False
        self.lbl_feedback.configure(text="", font=("Segoe UI", 18, "bold")) 
        
        self.mc_frame.grid_remove()
        self.entry_answer.grid_remove()
        
        self.current_word = self.scheduler.get_next()
        
        if not self.current_word:
            self.lbl_pos.configure(text="")
            self.lbl_meaning.configure(text="Hoàn thành tất cả từ vựng! 🎉", text_color="#00D2FF")
            self.lbl_phonetic.configure(text="")
            self.entry_answer.grid(row=3, column=0, pady=30)
            self.entry_answer.configure(state="disabled")
            return

        streak = self.current_word.correct_streak
        
        if streak == -1:
            self.lbl_pos.configure(text=self.current_word.pos)
            self.lbl_meaning.configure(text=self.current_word.word, text_color="#00D2FF")
            self.lbl_phonetic.configure(text=self.current_word.phonetic)
            
            self.lbl_feedback.configure(text=f"{self.current_word.full_meaning}\n\n(Học từ mới - Nhấn Enter để chuyển)", text_color="white", font=("Segoe UI", 20, "bold"))
            self.play_audio() 

        elif streak == 0:
            self.lbl_pos.configure(text=self.current_word.pos)
            self.lbl_meaning.configure(text=self.current_word.word, text_color="white")
            self.lbl_phonetic.configure(text=self.current_word.phonetic)
            
            self.setup_mc_options(mode=0)
            self.mc_frame.grid(row=3, column=0, pady=10)
            self.play_audio() 
            
        elif streak == 1:
            self.lbl_pos.configure(text="")
            self.lbl_meaning.configure(text=self.current_word.full_meaning, text_color="white")
            self.lbl_phonetic.configure(text="") 
            
            self.setup_mc_options(mode=1)
            self.mc_frame.grid(row=3, column=0, pady=10)
            self.cancel_replay() 
            
        elif streak == 2:
            self.lbl_pos.configure(text="")
            self.lbl_meaning.configure(text=self.current_word.full_meaning, text_color="white")
            self.lbl_phonetic.configure(text="") 
            
            self.entry_answer.grid(row=3, column=0, pady=30)
            self.entry_answer.configure(state="normal", fg_color="#343638", text_color="white")
            self.entry_answer.delete(0, 'end')
            self.entry_answer.focus_set()
            self.cancel_replay() 

    def _play_audio_thread(self, word):
        paths = download_audio(word)
        if paths:
            try:
                for idx, path in enumerate(paths):
                    # Thoát vòng lặp phát ngay lập tức nếu người dùng đã next sang từ khác
                    if not self.current_word or self.current_word.word != word:
                        break
                        
                    if os.path.exists(path):
                        pygame.mixer.music.load(path)
                        pygame.mixer.music.play()
                        
                        # Đợi file hiện tại phát xong (giảm tốc độ check xuống để code chạy mượt hơn)
                        while pygame.mixer.music.get_busy():
                            if not self.current_word or self.current_word.word != word:
                                pygame.mixer.music.stop()
                                break
                            time.sleep(0.05)
                            
                        # Chèn khoảng nghỉ siêu nhỏ (50ms) giữa các từ (nếu có nhiều file)
                        if idx < len(paths) - 1:
                            time.sleep(0)
            except Exception:
                pass

    def play_audio(self):
        if self.current_word:
            self.cancel_replay()
            threading.Thread(target=self._play_audio_thread, args=(self.current_word.word,), daemon=True).start()
            self.schedule_replay()

    def schedule_replay(self):
        if self.auto_replay and self.current_word:
            if self.current_word.correct_streak <= 0 or self.waiting_for_next:
                self.replay_job = self.after(4000, self.play_audio)

    def cancel_replay(self):
        if self.replay_job:
            self.after_cancel(self.replay_job)
            self.replay_job = None

    def cmd_skip(self):
        if not self.current_word or not self.scheduler: return
        self.cancel_replay()
        self.lbl_feedback.configure(text=f"Skipped: {self.current_word.word}", text_color="#FFD700")
        self.scheduler.skip_word()
        self.waiting_for_next = False
        self.after(2000, self.next_word)

    def submit_answer(self):
        if not self.current_word or self.waiting_for_next or self.current_word.correct_streak != 2: return
        self.cancel_replay()
        
        ans = self.entry_answer.get().strip().lower()
        correct_ans = self.current_word.word.strip().lower()
        
        self.entry_answer.configure(state="disabled")
        self.play_audio() 
        
        if ans == correct_ans:
            self.entry_answer.configure(fg_color="#1E4620", text_color="#4CAF50")
            self.lbl_feedback.configure(text="Tuyệt vời!", text_color="#4CAF50")
            self.scheduler.process_answer(is_correct=True)
            self.after(2000, self.next_word)
        else:
            self.entry_answer.configure(fg_color="#4A1919", text_color="#FF5252")
            self.lbl_feedback.configure(text=f"Sai rồi! Đáp án: {self.current_word.word}", text_color="#FF5252")
            self.scheduler.process_answer(is_correct=False)
            self.waiting_for_next = True

if __name__ == "__main__":
    app = VocabApp()
    app.mainloop()