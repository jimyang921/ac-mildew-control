# AC Mildew Control（空調防霉控制）開發驗證

從含有 `custom_components` 和 `tests` 的 Git 工作目錄執行。使用 Python 3.14.2 以上的 3.14 版。只需要本機，請不要將 pytest 指向家中正在運作的 HA。

```bash
python3.14 -m venv .venv-ac-mildew-control
source .venv-ac-mildew-control/bin/activate
python -m pip install 'homeassistant==2026.12.3' pytest pytest-asyncio ruff
python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/ac_mildew_control
ruff check custom_components/ac_mildew_control tests/ac_mildew_control
ruff format --check custom_components/ac_mildew_control tests/ac_mildew_control
```

測試在獨立暫存資料夾啟動 HA Core 基本服務和實體註冊表，載入 AC Mildew Control 與記憶體模擬冷氣。並存測試另外載入 `tests/ac_mildew_control/fixtures/v1_ac_control.yaml`，這是 V1 Blueprint 的固定副本。時間測試調整整合讀取的時間並卸載及重新載入設定項目，不會操作電腦時鐘、連入正式 HA 或真的等待兩小時。

名稱測試分別以英文及繁體中文建立裝置，核對整合名稱、裝置名稱、Domain、儲存鍵與 19 個實體。只在記憶體模擬冷氣上切換模擬與實控，確認裝置及實體識別維持不變。

`test_adjust.py` 透過 HA 的動作與按鈕驗證增減、秒數精度、調整幅度、暫停與重載、跨房隔離、過期指令、到期時點及寫入失敗。舊版資料測試在隔離設定項目載入不含調整幅度的 Beta 1 格式，檢查原有到期時間及偏好。Beta 3 的測試會確認新裝置預設每次加減 60 分鐘，剩餘時間不足或剛好一小時時無法減至零或以下，調整幅度不改寫到期時間，已保存的 10 分鐘設定在重載後仍有效。

發行 ZIP 只放自訂整合與操作手冊。維護測試使用 Git 工作目錄，請勿打包家中的清單、資料庫、連線設定或 .storage。

## Beta 4 可靠度回歸

`test_reliability.py` 使用 HA 服務、原始實體、V2 屬性和維修登錄檢查以下情境。

- 保留已確認的送風，重載後遇到另一輪送風不會補關。模擬模式不對原始冷氣下指令。
- 送風與關機沒回覆時最多送兩次。回報延遲、已執行才拋錯、切換冷房或新送風、連線中斷、其他控制器接手、取消時，驗證不會重送過期指令。
- 合併模式與溫度會等待模式確認。拒收時保留原防霉期限，也測試到期時間落在等待期間的情況。
- 風量不符會提示，仍能如期停機。繁體中文和英文的七種維修項目都能載入。
- HA Store 正常返回但沒有寫入時，啟動防霉、加時、取消和改偏好均須顯示錯誤。未確認停機的警示在重載後保留，舊指令不重播。

硬體測試前先完成上述隔離驗證。可在可丟棄的測試設定目錄中，以一般使用者執行真實寫入權限測試，或用兩個獨立 HA 程序驗證離線時錯過到期時間。正式 HA 的儲存目錄不得用來製造寫入故障。

## Beta 5 驗證

- `test_power.py`、`test_profiles.py` 透過 HA 服務檢查防霉期間與結束後的開機、重載、使用者接手、正常原生開機。大金與日立案例使用原機能力建立記憶體測試裝置，另有只支援模式切換的機型。
- `test_status.py`、`test_identity.py`、`test_reliability.py` 核對運轉狀態、翻譯、離線及指令重試。請在模擬模式下先確認一般送風與防霉的狀態不同。
- `test_capabilities.py`、`test_climate.py` 驗證無送風時一般倒數仍可用、功能恢復、廠商屬性隔離、單雙溫度範圍和步階，並覆蓋模式切換後步階改變。
- 跨版檢查使用可丟棄的 HA 目錄。舊版建立兩個房間，分別啟動關機及暫停防霉，保存實體識別與期限。換入新版後確認共 32 個實體、原 ID 和期限未變，調整兩個倒數再載入核對。禁止使用正式 HA 的儲存資料做測試。

## Beta 6 驗證

`test_unattended.py` 檢查冷氣不會因離線、拒收或遺失指令而無人關閉。

- 防霉中離線、暫停中離線、HA 重啟，以及離線期間倒數到期。對照組確認離線後變成冷房、關機或中途換過模式時，不會送出關機。
- 關機倒數到期時離線。同一模式會補做，不同模式會保留運轉並建立維修提示。
- 送風被默默忽略或回報錯誤時改為關機。有人在等待期間調溫時不關機。
- 開機尚未回報就按關機，涵蓋兩個指令都回報、關機遺失、開機遺失，以及有人改用其他模式。
- 儲存拋錯或默默失敗時，手動與定時關機都能停機。

HA 重啟案例在測試中以啟動階段重新載入模擬。跨程序的真實重啟使用獨立腳本驗證。

## Beta 7 驗證

`test_usage.py` 涵蓋累計與門檻、有無 Action 的判斷、歸零與保留、離線與重啟、升級、恢復模式和設定畫面。測試使用固定時鐘，由測試推進時間。模擬冷氣一律從關機開始，因為剛加入時已在運轉的冷氣會視為時間不可靠。

以下既有測試因規格改變而調整。

| 測試 | 原因 |
| --- | --- |
| `test_flow.py` 的 `test_source_selection_and_capabilities` | 模式清單改為自動模式勾選 |
| `test_identity.py`、`test_setup.py` 的 `test_preview_lifecycle` | 新增防霉啟動門檻，共 17 個實體 |
| `test_setup.py` 的 `test_flow_ownership_and_duplicate` | 設定步驟依原機能力使用不同說明 |
| `test_reliability.py` 的兩項風量測試 | 只改設定表單的欄位名稱 |
| `test_status.py` | 取消防霉後再按關機會重新防霉 |

## Beta 8 驗證

`test_timer_contract.py` 核對倒數感測器與 HA 計時器的狀態格式、指定時長的關機倒數、取消、停止防霉、無效要求，以及改名後的對應。`test_identity.py` 和 `test_setup.py` 改為 19 個實體。
