import os
import re
import json
import random
import asyncio
import threading
import customtkinter as ctk
import pygame
import edge_tts

# ==========================================
# 1. MODELS
# ==========================================
class Word:
    def __init__(self, text, phonetic, pos, meaning, group_name):
        self.text = text
        self.phonetic = phonetic
        self.pos = pos
        self.meaning = meaning
        self.group_name = group_name
        
        self.learning_level = 0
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
        
        with open(filepath, 'r', encoding='utf-8') as f:
            content = f.read().strip()
        
        raw_groups = re.split(r'\n\s*\n', content)
        
        for i, raw_group in enumerate(raw_groups):
            group_name = f"Group {i+1}"
            group = Group(group_name)
            
            lines = raw_group.strip().split('\n')
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                
                if '\t' in line:
                    parts = [p.strip() for p in line.split('\t') if p.strip()]
                else:
                    parts = line.split(None, 3)
                    
                if len(parts) >= 4:
                    word = parts[0]
                    phonetic = parts[1]
                    pos = parts[2]
                    meaning = " ".join(parts[3:]) 
                    
                    group.words.append(Word(word, phonetic, pos, meaning, group_name))
                    unique_pos.add(pos)
                    
            if group.words:
                groups.append(group)
                
        return groups, sorted(list(unique_pos))

# ==========================================
# 3. PROGRESS MANAGER
# ==========================================
class ProgressManager:
    def __init__(self, filepath="progress.json"):
        self.filepath = filepath
        self.data = self.load()

    def load(self):
        if os.path.exists(self.filepath):
            with open(self.filepath, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}

    def save(self):
        with open(self.filepath, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, indent=4)

    def sync_words(self, all_words):
        for word in all_words:
            if word.text in self.data:
                saved = self.data[word.text]
                word.learning_level = saved.get('level', 0)
                word.correct_count = saved.get('correct', 0)
                word.wrong_count = saved.get('wrong', 0)

    def update_word(self, word):
        self.data[word.text] = {
            'level': word.learning_level,
            'correct': word.correct_count,
            'wrong': word.wrong_count
        }

# ==========================================
# 4. AUDIO MANAGER
# ==========================================
class AudioManager:
    def __init__(self, audio_dir="audio"):
        self.audio_dir = audio_dir
        if not os.path.exists(self.audio_dir):
            os.makedirs(self.audio_dir)
        pygame.mixer.init()

    def play_audio(self, text):
        filepath = os.path.join(self.audio_dir, f"{text}.mp3")
        if os.path.exists(filepath):
            self._play_file(filepath)
        else:
            threading.Thread(target=self._download_and_play, args=(text, filepath), daemon=True).start()

    def _download_and_play(self, text, filepath):
        async def _download():
            communicate = edge_tts.Communicate(text, "en-US-AriaNeural")
            await communicate.save(filepath)
        
        asyncio.run(_download())
        self._play_file(filepath)

    def _play_file(self, filepath):
        try:
            pygame.mixer.music.load(filepath)
            pygame.mixer.music.play()
        except Exception as e:
            pass

# ==========================================
# 5. SCHEDULER (TRỘN NHÓM & QUẢN LÝ HÀNG ĐỢI)
# ==========================================
class Scheduler:
    def __init__(self, all_groups):
        self.all_groups = all_groups
        self.all_words = [w for g in all_groups for w in g.words]
        self.unseen_words = [] # Chứa tất cả các từ chưa hoàn thành
        self.active_queue = [] # Hàng đợi hiện tại (duy trì khoảng 5 từ)

    def start_session(self):
        # Lấy tất cả các từ cần học, gom thành 1 danh sách dài (nhưng vẫn giữ thứ tự nhóm)
        self.unseen_words = [w for w in self.all_words if w.learning_level < 4]
        # Bơm trước 5 từ vào hàng đợi để có chỗ trống mà chèn từ sai vào (như vậy có thể nhảy sang nhóm 2 nếu nhóm 1 < 5 từ)
        self._fill_queue(5)

    def _fill_queue(self, min_length):
        """Bơm thêm từ từ unseen_words vào hàng đợi nếu hàng đợi bị ngắn"""
        while len(self.active_queue) < min_length and self.unseen_words:
            self.active_queue.append(self.unseen_words.pop(0))

    def get_next_word(self):
        if not self.active_queue:
            return None
        return self.active_queue[0]

    def handle_correct(self):
        word = self.active_queue.pop(0)
        word.correct_count += 1
        word.learning_level += 1
        
        if word.learning_level < 4:
            # Nếu trả lời đúng mà chưa lên Max Level, cho lặp lại ngẫu nhiên từ vị trí số 4 đến 6
            self._fill_queue(6) # Đảm bảo queue có đủ độ dài
            insert_idx = random.randint(4, min(len(self.active_queue), 6))
            self.active_queue.insert(insert_idx, word)
            
        # Bơm thêm từ mới để hàng đợi luôn có độ dài tối thiểu
        self._fill_queue(5)

    def handle_wrong(self):
        word = self.active_queue.pop(0)
        word.wrong_count += 1
        word.learning_level = max(1, word.learning_level - 1)
        
        # Nếu sai, bắt buộc xuất hiện lại ở vị trí thứ 2, 3 hoặc 4
        insert_idx = random.randint(2, 4)
        
        # Kích hoạt từ ở nhóm khác (bơm thêm) nếu queue hiện tại ngắn hơn insert_idx
        self._fill_queue(insert_idx) 
        
        # Chèn vào hàng đợi
        actual_idx = min(len(self.active_queue), insert_idx)
        self.active_queue.insert(actual_idx, word)
        
        self._fill_queue(5)

    def skip_word(self):
        word = self.active_queue.pop(0)
        self.active_queue.append(word)

    def generate_mcq_options(self, correct_word, mode="en_vi"):
        options = [correct_word]
        
        # RÀNG BUỘC CHẶT CHẼ: Đáp án sai CHỈ lấy từ CÙNG NHÓM
        pool = [w for w in self.all_words if w.group_name == correct_word.group_name and w.text != correct_word.text]
        random.shuffle(pool)
        
        options.extend(pool[:3]) 
        random.shuffle(options)
        
        if mode == "en_vi":
            return [opt.meaning for opt in options], options.index(correct_word)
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
        self.bind("<Control-r>", lambda e: self.replay_audio())
        self.bind("<Control-s>", lambda e: self.skip_word())
        self.bind("<Escape>", lambda e: self.show_hint())
        self.bind("1", lambda e: self.handle_mcq_hotkey(0))
        self.bind("2", lambda e: self.handle_mcq_hotkey(1))
        self.bind("3", lambda e: self.handle_mcq_hotkey(2))
        self.bind("4", lambda e: self.handle_mcq_hotkey(3))

    def clear_screen(self):
        for widget in self.winfo_children():
            widget.destroy()

    # --- AUDIO LOOP CONTROL ---
    def start_audio_loop(self):
        self.stop_audio_loop() 
        self.replay_audio()
        self.audio_loop_id = self.after(4000, self.start_audio_loop)

    def stop_audio_loop(self):
        if hasattr(self, 'audio_loop_id') and self.audio_loop_id:
            self.after_cancel(self.audio_loop_id)
            self.audio_loop_id = None

    # --- SETUP SCREEN ---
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

    def choose_file(self):
        filepath = ctk.filedialog.askopenfilename(filetypes=[("Text Files", "*.txt")])
        if filepath:
            self.lbl_file.configure(text=f"Đã tải: {os.path.basename(filepath)}", text_color="white")
            
            self.groups, self.unique_pos = FileParser.parse_txt(filepath)
            self.all_words = [w for g in self.groups for w in g.words]
            
            self.prog_mgr = ProgressManager()
            self.prog_mgr.sync_words(self.all_words)
            
            self.scheduler = Scheduler(self.groups)
            self.btn_start.configure(state="normal")

    def start_learning(self):
        self.scheduler.start_session()
        self.init_learning_screen()

    # --- LEARNING SCREEN ---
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
        ctk.CTkButton(self.footer_frame, text="Replay (Ctrl+R)", command=self.replay_audio).pack(side="left", padx=5)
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

    # --- RENDERING ---
    def render_preview(self):
        w = self.current_word
        ctk.CTkLabel(self.content_frame, text="Preview", font=("Arial", 16, "italic"), text_color="gray").pack(pady=10)
        ctk.CTkLabel(self.content_frame, text=w.text, font=("Arial", 40, "bold")).pack(pady=10)
        ctk.CTkLabel(self.content_frame, text=f"{w.phonetic} - [{w.pos}]", font=("Arial", 18)).pack(pady=5)
        ctk.CTkLabel(self.content_frame, text=w.meaning, font=("Arial", 22)).pack(pady=20)
        ctk.CTkLabel(self.content_frame, text="(Nhấn ENTER để tiếp tục)", font=("Arial", 12)).pack(side="bottom", pady=20)

    def render_mcq(self, mode):
        w = self.current_word
        opts, self.mcq_correct_idx = self.scheduler.generate_mcq_options(w, mode)
        self.mcq_buttons = []
        self.pos_checkboxes = []
        
        if mode == "en_vi":
            title_text = f"{w.text}  {w.phonetic}"
        else:
            title_text = w.meaning
            
        ctk.CTkLabel(self.content_frame, text=title_text, font=("Arial", 36, "bold")).pack(pady=10)
        ctk.CTkLabel(self.content_frame, text="1. Chọn loại từ (có thể chọn nhiều):", font=("Arial", 16, "bold")).pack(pady=(10, 0))
        
        self.pos_vars = {}
        pos_frame = ctk.CTkScrollableFrame(self.content_frame, orientation="horizontal", height=50)
        pos_frame.pack(fill="x", padx=100, pady=5)
        
        for pos in self.unique_pos:
            var = ctk.BooleanVar(value=False)
            self.pos_vars[pos] = var
            cb = ctk.CTkCheckBox(pos_frame, text=pos, variable=var, font=("Arial", 14))
            cb.pack(side="left", padx=15, pady=10)
            self.pos_checkboxes.append(cb)

        ctk.CTkLabel(self.content_frame, text="2. Chọn nghĩa đúng:" if mode=="en_vi" else "2. Chọn từ đúng:", font=("Arial", 16, "bold")).pack(pady=(15, 0))
        grid_frame = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        grid_frame.pack(pady=5)
        
        for i, opt in enumerate(opts):
            btn = ctk.CTkButton(grid_frame, text=f"{i+1}. {opt}", font=("Arial", 18), height=50, width=350,
                                command=lambda idx=i: self.check_mcq(idx))
            btn.grid(row=i//2, column=i%2, padx=10, pady=10)
            self.mcq_buttons.append(btn)
            
        self.lbl_feedback = ctk.CTkLabel(self.content_frame, text="", font=("Arial", 16))
        self.lbl_feedback.pack(pady=5)

    def render_typing(self):
        w = self.current_word
        ctk.CTkLabel(self.content_frame, text="Gõ lại từ tiếng Anh", font=("Arial", 16, "italic"), text_color="gray").pack(pady=10)
        ctk.CTkLabel(self.content_frame, text=w.meaning, font=("Arial", 28, "bold")).pack(pady=20)
        
        self.typing_var = ctk.StringVar()
        self.typing_entry = ctk.CTkEntry(self.content_frame, textvariable=self.typing_var, font=("Arial", 24), width=300, justify="center")
        self.typing_entry.pack(pady=20)
        self.typing_entry.focus()
        
        self.lbl_feedback = ctk.CTkLabel(self.content_frame, text="", font=("Arial", 16))
        self.lbl_feedback.pack(pady=10)
        
        ctk.CTkButton(self.content_frame, text="Submit", command=self.check_typing, width=200, height=40).pack(pady=10)

    # --- LOGIC KIỂM TRA ---
    def check_mcq(self, idx):
        if self.is_answered: return 
        
        selected_pos = [pos for pos, var in self.pos_vars.items() if var.get()]
        if not selected_pos:
            self.lbl_feedback.configure(text="⚠️ Vui lòng tick chọn ít nhất 1 Loại từ!", text_color="orange")
            return
            
        self.is_answered = True
        self.stop_audio_loop() 
        
        for btn in self.mcq_buttons:
            btn.configure(state="disabled")
        for cb in self.pos_checkboxes:
            cb.configure(state="disabled")
            
        is_pos_correct = (self.current_word.pos in selected_pos)
        is_meaning_correct = (idx == self.mcq_correct_idx)
        
        self.mcq_buttons[self.mcq_correct_idx].configure(fg_color="green")
        
        if is_pos_correct and is_meaning_correct:
            self.lbl_feedback.configure(text="✅ Chính xác! (Nhấn Enter để tiếp tục)", text_color="green")
            self.scheduler.handle_correct()
        else:
            if not is_meaning_correct:
                self.mcq_buttons[idx].configure(fg_color="#c94f4f") 
                
            if not is_pos_correct and not is_meaning_correct:
                err_msg = f"Sai cả Loại từ (Đáp án: {self.current_word.pos}) và Nghĩa!"
            elif not is_pos_correct:
                err_msg = f"Sai Loại từ! Đáp án là: {self.current_word.pos}"
            else:
                err_msg = "Sai Nghĩa!"
                
            self.lbl_feedback.configure(text=f"❌ {err_msg}  (Nhấn Enter để tiếp tục)", text_color="#c94f4f")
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
        
        if ans == self.current_word.text.lower():
            self.lbl_feedback.configure(text=f"✅ Chính xác!   {self.current_word.phonetic}  (Nhấn Enter để tiếp tục)", text_color="green")
            self.scheduler.handle_correct()
        else:
            self.lbl_feedback.configure(text=f"❌ Sai! Từ đúng là: {self.current_word.text}   {self.current_word.phonetic}  (Nhấn Enter để tiếp tục)", text_color="#c94f4f")
            self.typing_entry.configure(state="normal")
            self.typing_entry.delete(0, 'end')
            self.typing_entry.insert(0, self.current_word.text)
            self.typing_entry.configure(state="disabled")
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
            
            if self.current_word.pos in self.pos_vars:
                self.pos_vars[self.current_word.pos].set(True)
                
            self.after(500, lambda: correct_btn.configure(fg_color=["#3a7ebf", "#1f538d"]))
        elif self.current_step == 3:
            current_txt = self.typing_var.get()
            target = self.current_word.text
            if len(current_txt) < len(target):
                self.typing_entry.insert("end", target[len(current_txt)])

    def save_progress(self):
        self.prog_mgr.save()
        print("Progress saved!")

# ==========================================
# ENTRY POINT
# ==========================================
if __name__ == "__main__":
    app = VocabApp()
    app.mainloop()