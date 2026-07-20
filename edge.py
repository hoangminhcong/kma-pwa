import os
import re
import json
import random
import asyncio
import threading
import time
import customtkinter as ctk  
import pygame
import edge_tts

# ==========================================
# 1. MODELS
# ==========================================
class Word:
    def __init__(self, text, phonetic, pos_list, meaning, group_name, synonyms=""):
        self.text = text
        self.phonetic = phonetic
        self.pos = pos_list  
        self.meaning = meaning
        self.synonyms = synonyms
        self.group_name = group_name
        
        self.learning_level = 0
        self.step_corrects = 0 
        self.target_corrects = random.randint(1, 2)
        self.correct_count = 0
        self.wrong_count = 0

class Group:
    def __init__(self, name):
        self.name = name
        self.words = []

# ==========================================
# 2. FILE PARSER
# ==========================================
class FileParser:
    @staticmethod
    def parse_txt(filepath):
        groups = []
        unique_pos = set()
        
        with open(filepath, 'r', encoding='utf-8-sig') as f:
            content = f.read().strip()
        
        raw_groups = re.split(r'\n\s*\n', content)
        
        for i, raw_group in enumerate(raw_groups):
            group_name = f"Group {i+1}"
            group = Group(group_name)
            
            lines = raw_group.strip().split('\n')
            
            merged_lines = []
            for line in lines:
                line = line.strip()
                if not line: continue
                if '/' not in line and merged_lines:
                    merged_lines[-1] += f"\t{line}"
                elif not re.search(r'[a-zA-Z/]', line) and merged_lines:
                    merged_lines[-1] += f" {line}"
                else:
                    merged_lines.append(line)

            for line in merged_lines:
                line = line.replace(';/', '').replace(';', '')
                synonyms = ""
                parts = []
                
                temp_parts = [p for p in line.split('\t') if p.strip()]
                if len(temp_parts) >= 2 and temp_parts[0].count('/') >= 2:
                    synonyms = " ".join(temp_parts[1:]).strip()
                    line = temp_parts[0] 
                
                if not parts and line.count('/') >= 2:
                    first_slash = line.find('/')
                    second_slash = line.find('/', first_slash + 1)
                    if first_slash != -1 and second_slash != -1:
                        w = line[:first_slash].strip()
                        p = line[first_slash:second_slash+1].strip()
                        m = line[second_slash+1:].strip()
                        parts = [w, p, m]
                
                if not parts:
                    if '\t' in line:
                        parts = [p.strip() for p in line.split('\t') if p.strip()]
                    else:
                        parts = line.split(None, 2)
                    
                if len(parts) >= 3:
                    word = parts[0]
                    phonetic = parts[1] if parts[1].startswith('/') else f"/{parts[1]}/"
                    
                    raw_pos = ""
                    meaning = ""
                    
                    if len(parts) >= 4:
                        if not synonyms and len(parts) > 4:
                            synonyms = parts[-1]
                            meaning = " ".join(parts[3:-1])
                        else:
                            raw_pos = parts[2]
                            meaning = " ".join(parts[3:])
                    elif len(parts) == 3:
                        meaning_part = parts[2]
                        match = re.match(r'^\((.*?)\)\s*(.*)', meaning_part)
                        if match:
                            raw_pos = match.group(1)
                            meaning = match.group(2)
                        else:
                            raw_pos = "phrase"
                            meaning = meaning_part
                            
                    pos_list = [p.strip().lower() for p in re.split(r'[/,]', raw_pos) if p.strip()]
                    
                    group.words.append(Word(word, phonetic, pos_list, meaning, group_name, synonyms))
                    for p in pos_list:
                        unique_pos.add(p)
                    
            if group.words:
                groups.append(group)
                
        return groups, sorted(list(unique_pos))

# ==========================================
# 3. PROGRESS MANAGER
# ==========================================
class ProgressManager:
    def __init__(self, filepath="progress.json"):
        self.filepath = filepath
        self.data = {}
        self.all_words = []
        self.load_data()

    def load_data(self):
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, 'r', encoding='utf-8') as f:
                    self.data = json.load(f)
            except Exception as e:
                print(f"Lỗi đọc file tiến độ: {e}")
                self.data = {}

    def sync_words(self, all_words):
        self.all_words = all_words
        for word in self.all_words:
            key = f"{word.group_name}_{word.text}"
            if key in self.data:
                saved = self.data[key]
                word.learning_level = saved.get("learning_level", 0)
                word.step_corrects = saved.get("step_corrects", 0)
                word.target_corrects = saved.get("target_corrects", random.randint(1, 2))
                word.correct_count = saved.get("correct_count", 0)
                word.wrong_count = saved.get("wrong_count", 0)

    def update_word(self, word):
        pass

    def save(self):
        for word in self.all_words:
            key = f"{word.group_name}_{word.text}"
            self.data[key] = {
                "learning_level": word.learning_level,
                "step_corrects": word.step_corrects,
                "target_corrects": word.target_corrects,
                "correct_count": word.correct_count,
                "wrong_count": word.wrong_count
            }
            
        with open(self.filepath, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, ensure_ascii=False, indent=4)

# ==========================================
# 4. AUDIO MANAGER
# ==========================================
class AudioManager:
    def __init__(self, audio_dir="C:\\Study\\DSA\\LearnEnglish\\audioo"): 
        self.audio_dir = audio_dir
        if not os.path.exists(self.audio_dir):
            os.makedirs(self.audio_dir)
            
        pygame.mixer.pre_init(frequency=44100, size=-16, channels=2, buffer=4096)
        pygame.mixer.init()
        
        self.downloading = set()
        self.lock = threading.Lock()
        self.play_lock = threading.Lock()

    def _is_audio_valid(self, filepath):
        """Kiểm tra xem file đã tồn tại và có 'dùng được' (không bị lỗi) hay không."""
        if not os.path.exists(filepath):
            return False
            
        # File âm thanh hợp lệ (MP3 từ edge-tts) phải lớn hơn 1KB. 
        if os.path.getsize(filepath) < 1024:
            return False
            
        try:
            pygame.mixer.Sound(filepath)
            return True
        except Exception:
            return True

    def play_audio(self, text):
        safe_text = "".join(c for c in text if c.isalnum() or c in " -_").strip()
        filepath = os.path.join(self.audio_dir, f"{safe_text}.mp3")
        
        if self._is_audio_valid(filepath):
            success = self._play_file(filepath)
            if not success: 
                self._safe_delete(filepath)
                threading.Thread(target=self._download_task, args=(text, filepath, True), daemon=True).start()
        else:
            self._safe_delete(filepath)
            threading.Thread(target=self._download_task, args=(text, filepath, True), daemon=True).start()

    def start_prefetch(self, words_list, progress_callback, complete_callback):
        print("\n🚀 [PREFETCH] Khởi động kiểm tra file và tải audio (nếu thiếu)...")
        threading.Thread(target=self._prefetch_loop, args=(words_list, progress_callback, complete_callback), daemon=True).start()

    def _prefetch_loop(self, words_list, progress_callback, complete_callback):
        unique_texts = list(set(w.text for w in words_list))
        total_words = len(unique_texts)
        current = 0

        for text in unique_texts:
            safe_text = "".join(c for c in text if c.isalnum() or c in " -_").strip()
            filepath = os.path.join(self.audio_dir, f"{safe_text}.mp3")
            
            if not self._is_audio_valid(filepath):
                self._safe_delete(filepath) 
                self._download_task(text, filepath, play_after=False)
                time.sleep(0.5) 
                
            current += 1
            if progress_callback:
                progress_callback(current, total_words)

        if complete_callback:
            complete_callback()

    def _safe_delete(self, filepath):
        with self.play_lock:
            try:
                if os.path.exists(filepath):
                    if pygame.mixer.music.get_busy():
                        pygame.mixer.music.stop()
                    if hasattr(pygame.mixer.music, 'unload'):
                        pygame.mixer.music.unload()
                    os.remove(filepath)
            except Exception:
                pass

    def _wait_and_play(self, text, filepath):
        while text in self.downloading:
            time.sleep(0.2)
        if os.path.exists(filepath):
            self._play_file(filepath)

    def _download_task(self, text, final_filepath, play_after=True):
        with self.lock:
            if text in self.downloading:
                if play_after:
                    threading.Thread(target=self._wait_and_play, args=(text, final_filepath), daemon=True).start()
                return 
            self.downloading.add(text)

        temp_filepath = final_filepath.replace(".mp3", ".tmp")
        
        async def _download():
            max_retries = 3 
            for attempt in range(max_retries):
                try:
                    communicate = edge_tts.Communicate(text, "en-US-AriaNeural")
                    await communicate.save(temp_filepath)
                    
                    if self._is_audio_valid(temp_filepath):
                        os.replace(temp_filepath, final_filepath)
                        return True
                    else:
                        self._safe_delete(temp_filepath)
                        
                except Exception:
                    self._safe_delete(temp_filepath)
                    if attempt < max_retries - 1:
                        await asyncio.sleep(1.5)
                    else:
                        return False

        success = asyncio.run(_download())
        
        with self.lock:
            self.downloading.discard(text)

        if success and play_after and os.path.exists(final_filepath):
            self._play_file(final_filepath)

    def _play_file(self, filepath):
        with self.play_lock:
            try:
                if pygame.mixer.music.get_busy():
                    pygame.mixer.music.stop()
                pygame.mixer.music.load(filepath)
                pygame.mixer.music.play()
                return True
            except Exception:
                return False

# ==========================================
# 5. SCHEDULER
# ==========================================
class Scheduler:
    def __init__(self, all_groups):
        self.all_groups = all_groups
        self.all_words = [w for g in all_groups for w in g.words]
        self.unseen_words = [] 
        self.active_queue = [] 

    def start_session(self):
        self.unseen_words = [w for w in self.all_words if w.learning_level < 4]
        self._fill_queue(5)

    def _fill_queue(self, min_length):
        while len(self.active_queue) < min_length and self.unseen_words:
            self.active_queue.append(self.unseen_words.pop(0))

    def get_next_word(self):
        if not self.active_queue:
            return None
        return self.active_queue[0]

    def handle_correct(self):
        word = self.active_queue.pop(0)
        word.correct_count += 1
        
        if word.learning_level == 0:
            word.learning_level = 1
            word.step_corrects = 0
            word.target_corrects = random.randint(1, 2)
        else:
            word.step_corrects += 1
            if word.step_corrects >= word.target_corrects:
                word.learning_level += 1
                word.step_corrects = 0
                word.target_corrects = random.randint(1, 2)
        
        if word.learning_level < 4:
            self._fill_queue(6) 
            insert_idx = random.randint(4, min(len(self.active_queue), 6))
            self.active_queue.insert(insert_idx, word)
            
        self._fill_queue(5)

    def handle_wrong(self):
        word = self.active_queue.pop(0)
        word.wrong_count += 1
        
        insert_idx = random.randint(2, 4)
        self._fill_queue(insert_idx) 
        
        actual_idx = min(len(self.active_queue), insert_idx)
        self.active_queue.insert(actual_idx, word)
        
        self._fill_queue(5)

    def skip_word(self):
        word = self.active_queue.pop(0)
        self.active_queue.append(word)

    def generate_mcq_options(self, correct_word, mode="en_vi"):
        options = [correct_word]
        
        pool = [w for w in self.all_words if w.group_name == correct_word.group_name and w.text != correct_word.text]
        random.shuffle(pool)
        
        options.extend(pool[:3]) 
        random.shuffle(options)
        
        if mode == "en_vi":
            opts_strs = []
            for opt in options:
                txt = f"({', '.join(opt.pos)}) {opt.meaning}"
                if opt.synonyms:
                    txt += f" | Syn: {opt.synonyms}"
                opts_strs.append(txt)
            return opts_strs, options.index(correct_word)
        else:
            return [f"{opt.text}  {opt.phonetic}" for opt in options], options.index(correct_word)

    def get_stats(self):
        total = len(self.all_words)
        learned = sum(1 for w in self.all_words if w.learning_level == 4)
        corrects = sum(w.correct_count for w in self.all_words)
        wrongs = sum(w.wrong_count for w in self.all_words)
        acc = 0 if (corrects + wrongs) == 0 else int((corrects / (corrects + wrongs)) * 100)
        return total, learned, total - learned, acc, corrects, wrongs

# ==========================================
# 6. UI COMPONENT
# ==========================================
class VocabApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        
        ctk.set_appearance_mode("dark")
        self.title("Vocabulary Master (SRS)")
        self.geometry("900x700")
        
        self.audio_mgr = AudioManager()
        self.is_answered = False 
        self.audio_loop_id = None 
        
        self.bind_global_hotkeys()
        self.init_setup_screen()

    def bind_global_hotkeys(self):
        self.bind("<Return>", lambda e: self.on_enter_pressed())
        self.bind("<Control-r>", lambda e: self.handle_replay_hotkey())
        self.bind("<Control-s>", lambda e: self.skip_word())
        self.bind("<Escape>", lambda e: self.show_hint())
        self.bind("1", lambda e: self.handle_mcq_hotkey(0))
        self.bind("2", lambda e: self.handle_mcq_hotkey(1))
        self.bind("3", lambda e: self.handle_mcq_hotkey(2))
        self.bind("4", lambda e: self.handle_mcq_hotkey(3))

    def clear_screen(self):
        for widget in self.winfo_children():
            widget.destroy()

    def start_audio_loop(self):
        self.stop_audio_loop() 
        self.replay_audio()
        self.audio_loop_id = self.after(4000, self.start_audio_loop)

    def stop_audio_loop(self):
        if hasattr(self, 'audio_loop_id') and self.audio_loop_id:
            self.after_cancel(self.audio_loop_id)
            self.audio_loop_id = None

    def init_setup_screen(self):
        self.stop_audio_loop()
        self.clear_screen()
        
        title = ctk.CTkLabel(self, text="📚 Vocabulary Master", font=("Arial", 36, "bold"))
        title.pack(pady=(80, 20))
        
        btn_choose = ctk.CTkButton(self, text="📁 Chọn File TXT Dữ Liệu", font=("Arial", 18), height=50, command=self.choose_file)
        btn_choose.pack(pady=20)
        
        self.lbl_file = ctk.CTkLabel(self, text="Chưa chọn file nào", font=("Arial", 14), text_color="gray")
        self.lbl_file.pack(pady=10)
        
        self.btn_start = ctk.CTkButton(self, text="🚀 Bắt Đầu Học", font=("Arial", 18, "bold"), height=50, state="disabled", command=self.start_learning)
        self.btn_start.pack(pady=40)
        
        self.btn_delete_prog = ctk.CTkButton(self, text="🗑️ Xóa Tiến Độ", font=("Arial", 16), height=40, fg_color="#c94f4f", hover_color="#a84343", command=self.delete_progress)
        self.btn_delete_prog.pack(pady=10)

    def choose_file(self):
        filepath = ctk.filedialog.askopenfilename(filetypes=[("Text Files", "*.txt")])
        if filepath:
            self.lbl_file.configure(text=f"Đang phân tích file...", text_color="white")
            self.update_idletasks()
            
            self.groups, self.unique_pos = FileParser.parse_txt(filepath)
            self.all_words = [w for g in self.groups for w in g.words]
            
            self.prog_mgr = ProgressManager()
            self.prog_mgr.sync_words(self.all_words)
            self.scheduler = Scheduler(self.groups)
            
            self.btn_start.configure(state="disabled")
            self.lbl_file.configure(text="Đang kiểm tra và tải Audio...", text_color="yellow")
            
            self.audio_mgr.start_prefetch(self.all_words, self.update_download_progress, self.on_download_complete)

    def update_download_progress(self, current, total):
        self.after(0, lambda c=current, t=total: self.lbl_file.configure(
            text=f"Đang kiểm tra/tải Audio ngầm: {c}/{t} từ", 
            text_color="#f39c12"
        ))

    def on_download_complete(self):
        self.after(0, self._enable_start)

    def _enable_start(self):
        self.lbl_file.configure(text="✅ Đã chuẩn bị xong toàn bộ Audio! Có thể bắt đầu học.", text_color="#2ecc71")
        self.btn_start.configure(state="normal")

    def start_learning(self):
        self.scheduler.start_session()
        self.init_learning_screen()

    def init_learning_screen(self):
        self.clear_screen()
        
        self.header_frame = ctk.CTkFrame(self)
        self.header_frame.pack(fill="x", padx=20, pady=10)
        
        self.lbl_stats = ctk.CTkLabel(self.header_frame, text="Stats", font=("Arial", 14))
        self.lbl_stats.pack(side="left", padx=20, pady=10)
        
        self.progress_bar = ctk.CTkProgressBar(self.header_frame, width=300)
        self.progress_bar.pack(side="right", padx=20, pady=10)
        
        self.content_frame = ctk.CTkFrame(self)
        self.content_frame.pack(fill="both", expand=True, padx=20, pady=10)
        
        self.footer_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.footer_frame.pack(fill="x", padx=20, pady=10)
        
        ctk.CTkButton(self.footer_frame, text="Main Menu", command=self.init_setup_screen).pack(side="left", padx=5)
        ctk.CTkButton(self.footer_frame, text="Replay (Ctrl+R)", command=self.handle_replay_hotkey).pack(side="left", padx=5)
        ctk.CTkButton(self.footer_frame, text="Hint (Esc)", command=self.show_hint).pack(side="left", padx=5)
        ctk.CTkButton(self.footer_frame, text="Skip (Ctrl+S)", command=self.skip_word).pack(side="left", padx=5)
        ctk.CTkButton(self.footer_frame, text="Save Progress", command=self.save_progress).pack(side="right", padx=5)
        
        self.load_next_word()

    def update_header_stats(self):
        total, learned, remain, acc, cor, wr = self.scheduler.get_stats()
        group_tag = f"[{self.current_word.group_name}]" if self.current_word else ""
        stat_text = f"{group_tag} Total: {total} | Learned: {learned} | Remain: {remain} | Acc: {acc}%"
        self.lbl_stats.configure(text=stat_text)
        
        if total > 0:
            self.progress_bar.set(learned / total)

    def load_next_word(self):
        self.stop_audio_loop()
        self.is_answered = False
        
        for widget in self.content_frame.winfo_children():
            widget.destroy()
            
        self.current_word = self.scheduler.get_next_word()
        
        if not self.current_word:
            ctk.CTkLabel(self.content_frame, text="🎉 Tuyệt vời! Bạn đã hoàn thành file này! 🎉", font=("Arial", 30, "bold")).pack(expand=True)
            self.update_header_stats()
            self.save_progress()
            return
            
        self.current_step = self.current_word.learning_level
        self.update_header_stats()
        
        if self.current_step == 0:
            self.replay_audio()
            self.render_preview()
        elif self.current_step == 1:
            self.start_audio_loop() 
            self.render_mcq("en_vi")
        elif self.current_step == 2:
            self.render_mcq("vi_en")
        elif self.current_step == 3:
            self.render_typing()

    def render_preview(self):
        w = self.current_word
        ctk.CTkLabel(self.content_frame, text="Preview", font=("Arial", 16, "italic"), text_color="gray").pack(pady=10)
        ctk.CTkLabel(self.content_frame, text=w.text, font=("Arial", 40, "bold")).pack(pady=10)
        
        pos_str = " / ".join(w.pos)
        ctk.CTkLabel(self.content_frame, text=f"{w.phonetic} - [{pos_str}]", font=("Arial", 18)).pack(pady=5)
        
        ctk.CTkLabel(self.content_frame, text=w.meaning, font=("Arial", 22)).pack(pady=15)
        
        if w.synonyms:
            ctk.CTkLabel(self.content_frame, text=f"Synonyms: {w.synonyms}", font=("Arial", 18, "italic"), text_color="#3a7ebf").pack(pady=5)
            
        ctk.CTkLabel(self.content_frame, text="(Nhấn ENTER để tiếp tục)", font=("Arial", 12)).pack(side="bottom", pady=20)

    def render_mcq(self, mode):
        w = self.current_word
        opts, self.mcq_correct_idx = self.scheduler.generate_mcq_options(w, mode)
        self.mcq_buttons = []
        
        if mode == "en_vi":
            title_text = f"{w.text}  {w.phonetic}"
            instruction_text = "Chọn nghĩa đúng:"
        else:
            title_text = f"({', '.join(w.pos)}) {w.meaning}"
            if w.synonyms:
                title_text += f"\n[Syn: {w.synonyms}]"
            instruction_text = "Chọn từ đúng:"
            
        ctk.CTkLabel(self.content_frame, text=title_text, font=("Arial", 32, "bold")).pack(pady=10)
        ctk.CTkLabel(self.content_frame, text=instruction_text, font=("Arial", 16, "bold")).pack(pady=(15, 0))

        grid_frame = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        grid_frame.pack(pady=5)
        
        for i, opt in enumerate(opts):
            btn = ctk.CTkButton(grid_frame, text=f"{i+1}. {opt}", font=("Arial", 18), height=50, width=400,
                                command=lambda idx=i: self.check_mcq(idx))
            btn.grid(row=i//2, column=i%2, padx=10, pady=10)
            self.mcq_buttons.append(btn)
            
        self.lbl_feedback = ctk.CTkLabel(self.content_frame, text="", font=("Arial", 16))
        self.lbl_feedback.pack(pady=5)

    def render_typing(self):
        w = self.current_word
        ctk.CTkLabel(self.content_frame, text="Gõ lại từ tiếng Anh", font=("Arial", 16, "italic"), text_color="gray").pack(pady=10)
        
        display_meaning = f"({', '.join(w.pos)}) {w.meaning}"
        if w.synonyms:
            display_meaning += f"\n(Synonyms: {w.synonyms})"
            
        ctk.CTkLabel(self.content_frame, text=display_meaning, font=("Arial", 28, "bold")).pack(pady=20)
        
        self.typing_var = ctk.StringVar()
        self.typing_entry = ctk.CTkEntry(self.content_frame, textvariable=self.typing_var, font=("Arial", 24), width=300, justify="center")
        self.typing_entry.pack(pady=20)
        self.typing_entry.focus()
        
        self.lbl_feedback = ctk.CTkLabel(self.content_frame, text="", font=("Arial", 16))
        self.lbl_feedback.pack(pady=10)
        
        ctk.CTkButton(self.content_frame, text="Submit", command=self.check_typing, width=200, height=40).pack(pady=10)

    def check_mcq(self, idx):
        if self.is_answered: return 
        
        self.is_answered = True
        self.stop_audio_loop() 
        
        for btn in self.mcq_buttons:
            btn.configure(state="disabled")
            
        self.focus()
            
        is_meaning_correct = (idx == self.mcq_correct_idx)
        self.mcq_buttons[self.mcq_correct_idx].configure(fg_color="green")
        
        if is_meaning_correct:
            sc = self.current_word.step_corrects
            tc = self.current_word.target_corrects
            self.lbl_feedback.configure(text=f"✅ Chính xác! ({sc + 1}/{tc}) (Nhấn Enter để tiếp tục)", text_color="green")
            self.scheduler.handle_correct()
        else:
            self.mcq_buttons[idx].configure(fg_color="#c94f4f") 
            self.lbl_feedback.configure(text=f"❌ Sai rồi! (Nhấn Enter để tiếp tục)", text_color="#c94f4f")
            self.scheduler.handle_wrong()
            
        self.prog_mgr.update_word(self.current_word)
        
        if self.current_step == 2:
            self.audio_mgr.play_audio(self.current_word.text)

    def check_typing(self):
        if self.is_answered: return
        
        ans = self.typing_var.get().strip().lower()
        if not ans: return
        
        self.is_answered = True
        self.typing_entry.configure(state="disabled")
        
        self.focus()
        
        if ans == self.current_word.text.strip().lower():
            sc = self.current_word.step_corrects
            tc = self.current_word.target_corrects
            self.lbl_feedback.configure(text=f"✅ Chính xác! ({sc + 1}/{tc})   {self.current_word.phonetic}  (Nhấn Enter để tiếp tục)", text_color="green")
            self.scheduler.handle_correct()
        else:
            self.lbl_feedback.configure(text=f"❌ Sai! Từ đúng là: {self.current_word.text}   {self.current_word.phonetic}  (Nhấn Enter để tiếp tục)", text_color="#c94f4f")
            self.scheduler.handle_wrong()
            
        self.prog_mgr.update_word(self.current_word)
        self.audio_mgr.play_audio(self.current_word.text)

    def on_enter_pressed(self):
        if not self.current_word: return
        
        if self.current_step == 0:
            self.scheduler.handle_correct()
            self.prog_mgr.update_word(self.current_word)
            self.load_next_word()
        elif self.current_step in [1, 2]:
            if self.is_answered:
                self.load_next_word()
        elif self.current_step == 3:
            if self.is_answered:
                self.load_next_word()
            else:
                self.check_typing()

    def handle_mcq_hotkey(self, idx):
        if self.is_answered: return
        if self.current_word and self.current_step in [1, 2]:
            if idx < len(self.mcq_buttons):
                self.check_mcq(idx)

    def handle_replay_hotkey(self):
        if not self.current_word: return
        if getattr(self, 'current_step', -1) == 1 and not self.is_answered:
            self.start_audio_loop() 
        else:
            self.replay_audio()

    def replay_audio(self):
        if self.current_word:
            self.audio_mgr.play_audio(self.current_word.text)

    def skip_word(self):
        if self.is_answered: return
        if self.current_word:
            self.scheduler.skip_word()
            self.load_next_word()

    def show_hint(self):
        if not self.current_word or self.is_answered: return
        if self.current_step in [1, 2]:
            correct_btn = self.mcq_buttons[self.mcq_correct_idx]
            correct_btn.configure(fg_color="green")
            self.after(500, lambda: correct_btn.configure(fg_color=["#3a7ebf", "#1f538d"]))
        elif self.current_step == 3:
            current_txt = self.typing_var.get()
            target = self.current_word.text
            if len(current_txt) < len(target):
                self.typing_entry.insert("end", target[len(current_txt)])

    def save_progress(self):
        self.prog_mgr.save()
        print("Progress saved!")

    def delete_progress(self):
        if os.path.exists("progress.json"):
            os.remove("progress.json")
            
        if hasattr(self, 'prog_mgr'):
            self.prog_mgr.data = {}
            for word in self.all_words:
                word.learning_level = 0
                word.step_corrects = 0
                word.target_corrects = random.randint(1, 2)
                word.correct_count = 0
                word.wrong_count = 0
                
        self.lbl_file.configure(text="Đã xóa toàn bộ tiến độ học!", text_color="#c94f4f")

if __name__ == "__main__":
    app = VocabApp()
    app.mainloop()