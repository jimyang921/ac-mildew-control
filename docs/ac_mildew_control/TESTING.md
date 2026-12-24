# AC Mildew Control（空調防霉控制）開發驗證

從含有 `custom_components`、`tests` 和舊版 `blueprints` 的 Git 工作目錄執行。使用 Python 3.14.2 以上的 3.14 版。只需要本機，請不要將 pytest 指向家中正在運作的 HA。

```bash
python3.14 -m venv .venv-ac-mildew-control
source .venv-ac-mildew-control/bin/activate
python -m pip install 'homeassistant==2026.12.3' pytest pytest-asyncio ruff
python -m pytest -q -o asyncio_default_fixture_loop_scope=function tests/ac_mildew_control
ruff check custom_components/ac_mildew_control tests/ac_mildew_control
ruff format --check custom_components/ac_mildew_control tests/ac_mildew_control
```

測試在獨立暫存資料夾啟動 HA Core 基本服務和實體註冊表，載入 AC Mildew Control 與記憶體模擬冷氣。並存測試另外載入舊版的 `blueprints/template/JimHome/ac_control.yaml`。時間測試調整整合讀取的時間並卸載及重新載入設定項目，不會操作電腦時鐘、連入正式 HA 或真的等待兩小時。

名稱測試分別以英文及繁體中文建立裝置，核對整合名稱、裝置名稱、Domain、儲存鍵與 15 個實體。只在記憶體模擬冷氣上切換模擬與實控，確認裝置及實體識別維持不變。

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
