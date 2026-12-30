# 開發與測試

需要 Python 3.14.2 以上的 3.14 版。測試只在暫存目錄啟動隔離的 HA，使用記憶體中的模擬冷氣，不會連到正式的 HA 或真的冷氣。**請不要把 pytest 指向家中正在運作的 HA。**

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-test.txt
ruff check .
ruff format --check .
pytest
```

## 專案內容

| 路徑 | 用途 |
| --- | --- |
| `custom_components/ac_mildew_control/` | 整合本體 |
| `controller.py` | 每台冷氣的控制流程。只有 `_send` 能對原機下指令 |
| `usage.py` | 累計製冷與除濕時間 |
| `countdown.py`、`feedback.py` | 倒數計算、等待與重試 |
| `tests/` | 測試。`conftest.py` 提供模擬冷氣 |
| `docs/guide.md` | 使用手冊 |

## 修改時請注意

- 改變行為要附測試。涉及時間的測試調整整合讀到的時間，不要真的等待。
- 不確定原機狀態時，寧可多送一次關機，也不要讓冷氣或風扇沒人關。有人改用其他模式時則不能覆蓋。
- 文字先改 `strings.json`，`translations/en.json` 內容必須相同，再更新 `zh-Hant.json`。
- 實體的 `unique_id` 和儲存格式要維持相容，升級後不能遺失設定或倒數。

## GitHub 上的檢查

- **Tests**：推送或開 PR 時，執行 Ruff 和 pytest。每週另以最新版 HA 執行一次，提早發現相容問題。
- **Validate**：以 Home Assistant 的 hassfest 和 HACS 檢查整合格式。

## 發布新版

1. 更新 `manifest.json` 的 `version`，並在 `CHANGELOG.md` 加上同一版本的段落。
2. 提升最低 HA 版本時，同步修改 `hacs.json`、`requirements-test.txt` 和 `README.md`。
3. 合併後推送 `v` 開頭的標籤，例如 `v2.0.0-beta.9`。標籤必須與 `version` 相符。
4. **Release** 流程測試通過後會建立草稿並附上 ZIP。檢查內容，再到 GitHub 按下發布。HACS 只認已發布的 Release，草稿和單獨的標籤都不算。

要在本機產生相同的 ZIP，執行 `python scripts/package.py`，檔案會放在 `dist/`。
