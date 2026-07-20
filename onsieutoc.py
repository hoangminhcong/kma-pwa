import os
import re
import random
import asyncio
import threading
import time
import customtkinter as ctk  
import pygame
import edge_tts
from mutagen.mp3 import MP3

# ==========================================
# 1. MODELS
# ==========================================
class Word:
    def __init__(self, text, phonetic, pos_list, meaning, group_name, synonyms=""):
        self.text = text
        self.phonetic = phonetic
        self.pos = pos_list  
        self.meaning = meaning
        self.group_name = group_name
        self.synonyms = synonyms 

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
                if not re.search(r'[a-zA-Z/]', line) and merged_lines:
                    merged_lines[-1] += f" {line}"
                else:
                    merged_lines.append(line)

            for line in merged_lines:
                line = line.replace(';/', '').replace(';', '')
                
                if '\t' in line:
                    parts = [p.strip() for p in line.split('\t') if p.strip()]
                else:
                    parts = line.split(None, 2)
                    
                if len(parts) >= 3:
                    word = parts[0]
                    phonetic = parts[1] if parts[1].startswith('/') else f"/{parts[1]}/"
                    
                    raw_pos = ""
                    meaning = ""
                    synonyms = ""
                    
                    if len(parts) >= 4:
                        meaning_part = parts[2]
                        synonyms = " ".join(parts[3:])
                        match = re.match(r'^\((.*?)\)\s*(.*)', meaning_part)
                        if match:
                            raw_pos = match.group(1)
                            meaning = match.group(2)
                        else:
                            raw_pos = "phrase"
                            meaning = meaning_part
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
# 3. AUDIO MANAGER (ĐA LUỒNG + CHỐNG KẸT + LỌC TÊN FILE)
# ==========================================
class AudioManager:
    def __init__(self, audio_dir=r"C:\Study\DSA\LearnEnglish\audioo"):
        self.audio_dir = audio_dir
        if not os.path.exists(self.audio_dir):
            os.makedirs(self.audio_dir)
        pygame.mixer.init()
        
        self.downloading = set()
        self.failed_downloads = set() 
        self.lock = threading.Lock()
        self.play_lock = threading.Lock()

    def _get_safe_filepath(self, text):
        """Lọc bỏ các ký tự cấm của Windows (/, ?, *, \, :, <, >, |) ra khỏi tên file"""
        safe_text = "".join(c for c in text if c.isalnum() or c in " -_").strip()
        return os.path.join(self.audio_dir, f"{safe_text}.mp3")

    def is_audio_ready(self, text):
        if text in self.failed_downloads:
            return True 
            
        filepath = self._get_safe_filepath(text)
        return os.path.exists(filepath) and os.path.getsize(filepath) > 0

    def play_audio(self, text):
        filepath = self._get_safe_filepath(text)
        
        if os.path.exists(filepath):
            if os.path.getsize(filepath) > 0:
                success = self._play_file(filepath)
                if success:
                    print(f"📁 [TRONG FOLDER] Phát: {text}")
                else:
                    print(f"⚠️ [LỖI FOLDER] File hỏng, đang tải lại: {text}")
                    self._safe_delete(filepath)
                    threading.Thread(target=self._download_task, args=(text, filepath, True), daemon=True).start()
            else:
                print(f"⚠️ [LỖI FOLDER] File rỗng, đang tải lại: {text}")
                self._safe_delete(filepath)
                threading.Thread(target=self._download_task, args=(text, filepath, True), daemon=True).start()
        else:
            print(f"🌐 [TRÊN MẠNG] Đang yêu cầu tải: {text}")
            threading.Thread(target=self._download_task, args=(text, filepath, True), daemon=True).start()

    def start_prefetch(self, words_list):
        print(f"\n🚀 [PREFETCH] Kích hoạt luồng chạy ngầm tải {len(words_list)} audio...")
        threading.Thread(target=self._prefetch_loop, args=(words_list,), daemon=True).start()

    def _prefetch_loop(self, words_list):
        for word_obj in words_list:
            text = word_obj.text
            filepath = self._get_safe_filepath(text)
            
            if not os.path.exists(filepath) or os.path.getsize(filepath) == 0:
                self._download_task(text, filepath, play_after=False)
                # Tăng thời gian nghỉ lên 1.5s để Microsoft không chặn
                time.sleep(1.5) 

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
            max_retries = 3 # CƠ CHẾ THỬ LẠI 3 LẦN
            for attempt in range(max_retries):
                try:
                    communicate = edge_tts.Communicate(text, "en-US-AriaNeural")
                    await communicate.save(temp_filepath)
                    
                    if os.path.exists(temp_filepath) and os.path.getsize(temp_filepath) > 0:
                        try:
                            audio = MP3(temp_filepath)
                            audio.delete()
                            audio.save()
                        except Exception:
                            pass
                        
                        try:
                            with self.play_lock:
                                pygame.mixer.music.load(temp_filepath)
                                if hasattr(pygame.mixer.music, 'unload'):
                                    pygame.mixer.music.unload()
                                    
                            os.replace(temp_filepath, final_filepath)
                            if play_after:
                                print(f"✅ [TẢI XONG & PHÁT] {text}")
                            else:
                                print(f"🥷 [PREFETCH XONG] {text}")
                            return True
                        except Exception:
                            self._safe_delete(temp_filepath)
                            return False # Lỗi file hỏng thì bỏ luôn, ko thử lại
                    else:
                        self._safe_delete(temp_filepath)
                except Exception:
                    self._safe_delete(temp_filepath)
                
                # Nếu chạy xuống tới đây nghĩa là mạng lỗi -> Ngủ xíu rồi thử lại
                if attempt < max_retries - 1:
                    await asyncio.sleep(2) # Nghỉ 2s trước khi thử lại
            
            return False # 3 lần đều hỏng thì chịu thua

        success = asyncio.run(_download())
        
        if not success:
            self.failed_downloads.add(text)
            print(f"❌ [TẢI THẤT BẠI] Đã thử 3 lần nhưng không tải được: {text}")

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
# 4. SURVIVAL SCHEDULER
# ==========================================
class SurvivalScheduler:
    def __init__(self, randomized_words):
        self.all_words = randomized_words
        self.queue = []

    def start_session(self):
        self.queue = self.all_words.copy()

    def get_next_word(self):
        if not self.queue:
            return None
        return self.queue.pop(0)

    def generate_mcq_options(self, correct_word):
        options = [correct_word]
        pool = [w for w in self.all_words if w.text != correct_word.text]
        random.shuffle(pool)
        
        options.extend(pool[:3]) 
        random.shuffle(options)
        
        return [f"({', '.join(opt.pos)}) {opt.meaning}" for opt in options], options.index(correct_word)

# ==========================================
# 5. UI COMPONENT
# ==========================================
class VocabApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        
        ctk.set_appearance_mode("dark")
        self.title("Vocabulary Master - Ôn Siêu Tốc ⚡")
        self.geometry("900x700")
        
        self.audio_mgr = AudioManager()
        self.is_answered = False 
        self.timer_id = None
        self.time_left = 10  
        self.lives = 3
        self.score = 0
        
        self.bind_global_hotkeys()
        self.init_setup_screen()

    def bind_global_hotkeys(self):
        self.bind("<Control-r>", lambda e: self.replay_audio())
        self.bind("1", lambda e: self.handle_mcq_hotkey(0))
        self.bind("2", lambda e: self.handle_mcq_hotkey(1))
        self.bind("3", lambda e: self.handle_mcq_hotkey(2))
        self.bind("4", lambda e: self.handle_mcq_hotkey(3))

    def clear_screen(self):
        self.stop_timer()
        for widget in self.winfo_children():
            widget.destroy()

    def stop_timer(self):
        if self.timer_id:
            self.after_cancel(self.timer_id)
            self.timer_id = None

    def init_setup_screen(self):
        self.clear_screen()
        
        title = ctk.CTkLabel(self, text="⚡ Ôn Siêu Tốc ⚡", font=("Arial", 40, "bold"), text_color="#f39c12")
        title.pack(pady=(80, 20))
        
        desc = ctk.CTkLabel(self, text="Mỗi từ 10 giây. Bạn có 3 mạng. Chọn sai hoặc hết giờ sẽ mất 1 mạng!", font=("Arial", 16))
        desc.pack(pady=10)
        
        btn_choose = ctk.CTkButton(self, text="📁 Chọn File TXT Dữ Liệu", font=("Arial", 18), height=50, command=self.choose_file)
        btn_choose.pack(pady=20)
        
        self.lbl_file = ctk.CTkLabel(self, text="Chưa chọn file nào", font=("Arial", 14), text_color="gray")
        self.lbl_file.pack(pady=10)
        
        self.btn_start = ctk.CTkButton(self, text="🚀 Bắt Đầu", font=("Arial", 18, "bold"), height=50, state="disabled", command=self.start_learning)
        self.btn_start.pack(pady=40)

    def choose_file(self):
        filepath = ctk.filedialog.askopenfilename(filetypes=[("Text Files", "*.txt")])
        if filepath:
            self.lbl_file.configure(text=f"Đang chuẩn bị dữ liệu...", text_color="yellow")
            groups, _ = FileParser.parse_txt(filepath)
            
            all_words = [w for g in groups for w in g.words]
            random.shuffle(all_words)
            
            self.scheduler = SurvivalScheduler(all_words)
            
            self.target_words = all_words
            
            self.audio_mgr.start_prefetch(all_words)
            
            self.btn_start.configure(state="disabled")
            self.check_audio_ready()

    def check_audio_ready(self):
        if not hasattr(self, 'target_words'): return
        
        ready_count = sum(1 for w in self.target_words if self.audio_mgr.is_audio_ready(w.text))
        total = len(self.target_words)
        
        if ready_count >= total:
            self.btn_start.configure(state="normal", text="🚀 Bắt Đầu")
            self.lbl_file.configure(text=f"✅ Audio sẵn sàng! Đã tải đủ 100% danh sách.", text_color="#2ecc71")
        else:
            self.btn_start.configure(text=f"⏳ Đang tải Audio... ({ready_count}/{total})", state="disabled")
            self.after(500, self.check_audio_ready)

    def start_learning(self):
        self.lives = 3
        self.score = 0
        self.scheduler.start_session()
        self.init_learning_screen()

    def init_learning_screen(self):
        self.clear_screen()
        
        self.header_frame = ctk.CTkFrame(self)
        self.header_frame.pack(fill="x", padx=20, pady=10)
        
        self.lbl_score = ctk.CTkLabel(self.header_frame, text=f"Điểm: {self.score}", font=("Arial", 18, "bold"))
        self.lbl_score.pack(side="left", padx=20, pady=10)
        
        self.lbl_timer = ctk.CTkLabel(self.header_frame, text="⏳ 10s", font=("Arial", 20, "bold"), text_color="#f39c12")
        self.lbl_timer.pack(side="right", padx=20, pady=10)
        
        self.lbl_lives = ctk.CTkLabel(self.header_frame, text="❤️" * self.lives, font=("Arial", 18))
        self.lbl_lives.pack(side="right", padx=20, pady=10)
        
        self.content_frame = ctk.CTkFrame(self)
        self.content_frame.pack(fill="both", expand=True, padx=20, pady=10)
        
        self.footer_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.footer_frame.pack(fill="x", padx=20, pady=10)
        
        ctk.CTkButton(self.footer_frame, text="Thoát", command=self.init_setup_screen, fg_color="#c94f4f", hover_color="#a84343").pack(side="left", padx=5)
        ctk.CTkButton(self.footer_frame, text="Nghe Lại (Ctrl+R)", command=self.replay_audio).pack(side="right", padx=5)
        
        self.load_next_word()

    def load_next_word(self):
        self.is_answered = False
        self.stop_timer()
        
        for widget in self.content_frame.winfo_children():
            widget.destroy()
            
        self.current_word = self.scheduler.get_next_word()
        
        if not self.current_word:
            self.show_victory()
            return
            
        self.lbl_score.configure(text=f"Điểm: {self.score}")
        self.render_mcq()
        self.audio_mgr.play_audio(self.current_word.text)
        
        self.time_left = 10
        self.lbl_timer.configure(text=f"⏳ {self.time_left}s", text_color="#f39c12")
        self.update_timer()

    def update_timer(self):
        if self.is_answered:
            return
            
        self.time_left -= 1
        
        if self.time_left <= 3: 
            self.lbl_timer.configure(text=f"⏳ {self.time_left}s", text_color="#e74c3c")
        else:
            self.lbl_timer.configure(text=f"⏳ {self.time_left}s", text_color="#f39c12")
            
        if self.time_left <= 0:
            self.handle_wrong(timeout=True)
        else:
            self.timer_id = self.after(1000, self.update_timer)

    def render_mcq(self):
        w = self.current_word
        opts, self.mcq_correct_idx = self.scheduler.generate_mcq_options(w)
        self.mcq_buttons = []
            
        ctk.CTkLabel(self.content_frame, text=w.text, font=("Arial", 46, "bold")).pack(pady=(20, 5))
        ctk.CTkLabel(self.content_frame, text=w.phonetic, font=("Arial", 20, "italic"), text_color="gray").pack(pady=(0, 5))
        
        if w.synonyms:
            ctk.CTkLabel(self.content_frame, text=f"Đồng nghĩa: {w.synonyms}", font=("Arial", 16, "italic"), text_color="#3498db").pack(pady=(0, 15))
        else:
            ctk.CTkLabel(self.content_frame, text="", font=("Arial", 16)).pack(pady=(0, 15))

        grid_frame = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        grid_frame.pack(pady=5)
        
        for i, opt in enumerate(opts):
            btn = ctk.CTkButton(grid_frame, text=f"{i+1}. {opt}", font=("Arial", 18), height=60, width=380,
                                command=lambda idx=i: self.check_mcq(idx))
            btn.grid(row=i//2, column=i%2, padx=15, pady=15)
            self.mcq_buttons.append(btn)
            
        self.lbl_feedback = ctk.CTkLabel(self.content_frame, text="", font=("Arial", 18, "bold"))
        self.lbl_feedback.pack(pady=20)

    def check_mcq(self, idx):
        if self.is_answered: return 
        
        self.is_answered = True
        self.stop_timer()
        
        for btn in self.mcq_buttons:
            btn.configure(state="disabled")
            
        is_meaning_correct = (idx == self.mcq_correct_idx)
        self.mcq_buttons[self.mcq_correct_idx].configure(fg_color="green")
        
        if is_meaning_correct:
            self.score += 10
            self.lbl_feedback.configure(text="✅ Chính xác!", text_color="green")
            self.after(500, self.load_next_word) 
        else:
            self.mcq_buttons[idx].configure(fg_color="#c94f4f")
            self.handle_wrong(timeout=False)

    def handle_wrong(self, timeout=False):
        self.is_answered = True
        self.stop_timer()
        
        for btn in self.mcq_buttons:
            btn.configure(state="disabled")
            
        self.mcq_buttons[self.mcq_correct_idx].configure(fg_color="green")
        
        self.lives -= 1
        self.lbl_lives.configure(text="❤️" * self.lives)
        
        if timeout:
            self.lbl_feedback.configure(text="⏰ Hết giờ! Mất 1 mạng.", text_color="#c94f4f")
        else:
            self.lbl_feedback.configure(text="❌ Sai rồi! Mất 1 mạng.", text_color="#c94f4f")
            
        if self.lives <= 0:
            self.after(1500, self.show_game_over)
        else:
            self.after(1500, self.load_next_word)

    def show_game_over(self):
        self.clear_screen()
        ctk.CTkLabel(self, text="💀 GAME OVER 💀", font=("Arial", 50, "bold"), text_color="#e74c3c").pack(pady=(120, 20))
        ctk.CTkLabel(self, text=f"Điểm của bạn: {self.score}", font=("Arial", 24)).pack(pady=10)
        
        btn_retry = ctk.CTkButton(self, text="🔄 Học Lại Từ Đầu", font=("Arial", 20, "bold"), height=50, command=self.start_learning)
        btn_retry.pack(pady=40)
        
        ctk.CTkButton(self, text="Thoát Menu", font=("Arial", 16), command=self.init_setup_screen, fg_color="transparent", border_width=1).pack()

    def show_victory(self):
        self.clear_screen()
        ctk.CTkLabel(self, text="🏆 HOÀN THÀNH XUẤT SẮC 🏆", font=("Arial", 40, "bold"), text_color="#2ecc71").pack(pady=(120, 20))
        ctk.CTkLabel(self, text=f"Tổng điểm: {self.score} | Sinh mệnh còn lại: {self.lives}", font=("Arial", 24)).pack(pady=10)
        
        btn_retry = ctk.CTkButton(self, text="🔄 Chơi Lại", font=("Arial", 20, "bold"), height=50, command=self.start_learning)
        btn_retry.pack(pady=40)
        
        ctk.CTkButton(self, text="Thoát Menu", font=("Arial", 16), command=self.init_setup_screen, fg_color="transparent", border_width=1).pack()

    def handle_mcq_hotkey(self, idx):
        if self.is_answered: return
        if self.current_word:
            if idx < len(self.mcq_buttons):
                self.check_mcq(idx)

    def replay_audio(self):
        if self.current_word:
            self.audio_mgr.play_audio(self.current_word.text)

if __name__ == "__main__":
    app = VocabApp()
    app.mainloop()