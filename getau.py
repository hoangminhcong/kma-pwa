import os
import requests
import time

# 1. Cấu hình thư mục lưu file
save_dir = r"LearnEnglish\audioo"
os.makedirs(save_dir, exist_ok=True)

# 2. Danh sách từ của bạn
danh_sach_tu = """
copywriter	/ˈkɑː.piˌraɪ.t̬ɚ/	(n) người viết quảng cáo
foster	/ˈfɑː.stɚ/	(v) thúc đẩy, nuôi dưỡng
Buy - in	/ˈbaɪ ɪn/	sự đồng thuận
scope Statement	/skoʊp ˈsteɪt.mənt/	(n) tuyên bố vi phạm
charm 	/tʃɑːrm/	(n) quyến rũ
break ground	/breɪk ɡraʊnd/	khởi công
passionate	/ˈpæs.ə.nət/	(adj) đam mê
resident	/ˈrez.ə.dənt/	(n) cư dân
residence	/ˈrez.ə.dəns/	(n) việc cư trú
novice	/ˈnɑː.vɪs/	(n) người bắ đầu
nestle	/ˈnes.əl/	ẩn mình
gourment	/ˈɡʊr.meɪ/	(n) người sành ăn (adj) hảo hạng
shampoo	/ʃæmˈpuː/	
lotion	/ˈloʊ.ʃən/	
manage to do sth/succeed indoing sth	/ˈmæn.ɪdʒ tə duː ˌes.tiːˈeɪtʃ/ ; /səkˈsiːd ɪn ˈduː.ɪŋ ˌes.tiːˈeɪtʃ/	xoay sở
tastefully	/ˈteɪst.fəl.i/	(adv) có gi, có thẩm mỹ
toiletry	/ˈtɔɪ.lə.tri/	(n) đồ vệ sinh dưỡng da
happen to do sth	/ˈhæp.ən tə duː ˌes.tiːˈeɪtʃ/	tình cờ
"""

def extract_word(raw_line):
    line = raw_line.strip()
    if not line:
        return None
    
    if '\t' in line:
        word = line.split('\t')[0]
    else:
        word = line.split('/')[0]
        
    word = word.strip().lower()
    word = word.replace(" - ", "-")
    word = word.split('/')[0].strip()
    
    return word

def download_audio(original_word):
    word = extract_word(original_word)
    if not word:
        return

    print(f"Đang xử lý: '{word}'...")
    url_word = word.replace(" ", "%20")
    
    url_ejoy = f"https://api.ejoy-english.com/api/dictionaries/voice?word={url_word}&type=us"
    url_backup = f"https://api.dictionaryapi.dev/media/pronunciations/en/{url_word}-us.mp3"

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
    }
    
    file_name = word.replace(" ", "_") + ".mp3"
    file_path = os.path.join(save_dir, file_name)

    # Thử nguồn 1: eJOY
    try:
        response = requests.get(url_ejoy, headers=headers, timeout=5)
        if response.status_code == 200 and len(response.content) > 1000:
            with open(file_path, "wb") as f:
                f.write(response.content)
            print(f"  -> Thành công (eJOY): {file_name}")
            return # Thoát hàm nếu thành công
        else:
            print(f"  -> eJOY không có file, chuyển sang dự phòng...")
    except requests.exceptions.RequestException:
        print(f"  -> eJOY sập kết nối, chuyển sang dự phòng...")

    # Thử nguồn 2: API Backup nếu nguồn 1 thất bại
    try:
        resp_backup = requests.get(url_backup, headers=headers, timeout=5)
        if resp_backup.status_code == 200:
            with open(file_path, "wb") as f:
                f.write(resp_backup.content)
            print(f"  -> Thành công (Backup): {file_name}")
        else:
             print(f"  -> Thất bại: Cả 2 server đều không có file (hoặc không hỗ trợ cụm từ này).")
    except Exception as e:
        print(f"  -> Lỗi kết nối nguồn dự phòng: {e}")

# Chạy vòng lặp
lines = danh_sach_tu.strip().split('\n')
print(f"Bắt đầu tải {len(lines)} từ...\n" + "-"*30)

for line in lines:
    download_audio(line)
    time.sleep(1)

print("-" * 30 + "\nHoàn tất tải file!")