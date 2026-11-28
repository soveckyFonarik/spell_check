import os
import json
import glob
import time
from statistics import median
from services.parser import parse_docx
from services.checker import run_check

DATA_DIR = os.path.join(os.path.dirname(__file__), "data_source")

def load_ground_truth(json_path):
    """
    Загружает эталон.
    Ожидается формат: 
    [{"word": "Соорума", "position": 141, "correct": "Сорум"}, ...]
    ИЛИ просто список правильных слов.
    """
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)

def evaluate():
    docx_files = glob.glob(os.path.join(DATA_DIR, "**", "*.docx"), recursive=True)
    if not docx_files:
        print("Нет .docx файлов в data_source")
        return

    tp, fp, fn = 0, 0, 0
    times = []

    for docx_path in docx_files:
        base = os.path.splitext(docx_path)[0]
        json_path = base + ".json"
        if not os.path.exists(json_path):
            print(f"⚠️ Пропуск {docx_path} — нет JSON разметки.")
            continue

        parsed = parse_docx(docx_path)
        if parsed.error:
            continue
            
        # Замеряем время
        t0 = time.time()
        result = run_check(parsed.text)
        elapsed = time.time() - t0
        times.append(elapsed)

        gt_errors = load_ground_truth(json_path)
        
        # Приводим предсказания и эталон к множеству (word, position)
        # Если в JSON разметке только слова без позиций, используйте set(e['word'] for e in ...)
        gt_set = set((e.get("word", "").lower(), e.get("position", -1)) for e in gt_errors)
        
        # Из нашего результата берем только misspelled (реальные ошибки)
        pred_set = set((e["word"].lower(), e["position"]) for e in result["misspelled"])

        # Считаем TP, FP, FN
        tp += len(gt_set & pred_set)
        fp += len(pred_set - gt_set)
        fn += len(gt_set - pred_set)

    # Итоговые метрики
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    median_time = median(times) if times else 0.0

    print("\n" + "="*40)
    print(f"📊 РЕЗУЛЬТАТЫ ОЦЕНКИ")
    print(f"Файлов обработано: {len(times)}")
    print(f"Precision: {precision:.4f}")
    print(f"Recall:    {recall:.4f}")
    print(f"F1-score:  {f1:.4f}")
    print(f"Медианное время на документ: {median_time:.3f} сек")
    print("="*40)

if __name__ == "__main__":
    evaluate()