# 使用手冊

以下以來源 `climate.office_unit`、房間「書房」為例。請換成自己的實體名稱。

## 防霉怎麼運作

1. 用本整合的冷氣實體關機，或關機倒數到期。
2. 累計的製冷或除濕時間達到「防霉啟動門檻」，就切到送風，並開始防霉倒數。沒達到就直接關機，時間留到下次繼續累計。
3. 防霉期間冷氣實體顯示 `off`。重複按關機不會中斷防霉，要提前結束請按「停止防霉並關機」。
4. 倒數結束，確認仍是同一輪送風，才要求原機關機。

例如連續三次各開冷房 4 分鐘，前兩次直接關機，第三次累計 12 分鐘，就會防霉。

### 哪些時間會累計

| 冷氣 | 會累計 | 不累計 |
| --- | --- | --- |
| 會回報實際運轉狀態（`hvac_action`） | 實際製冷與除濕 | 暖房、除霜、送風、待機 |
| 不會回報 | 冷房與除濕模式，以及有勾選的自動 | 暖房、送風、沒勾選的自動 |

- 本整合會自動判斷是哪一種。原機至少回報過一次製冷或除濕，才視為會回報。
- 不會回報的冷氣，累計的是**模式開啟的時間**，不代表壓縮機一直在運轉。
- 關機時只看累計時間，不看當下的模式。冷房 20 分鐘後切到送風 5 分鐘再關機，仍會防霉。

### 什麼時候歸零

- 防霉吹到期，並確認原機已關機。
- 自己開送風或暖房，連續吹滿「下次防霉時長」。中途製冷、關機、待機、離線或 HA 重啟就從頭計時。

按「停止防霉並關機」、「取消防霉倒數並繼續送風」，或防霉途中重新開冷房，都不會歸零。**取消防霉後若很快又按關機，會重新防霉**，想立即停機請按「停止防霉並關機」。

### 不確定時會防霉

運轉中 HA 重啟、原機離線，或剛升級、剛加入時冷氣已在運轉，本整合不知道實際運轉多久。這時 `mildew_time_reliable` 為 `false`，下次關機會照樣防霉，吹完後恢復正常累計。

### 關機後再開機

- 一般關機後，轉送原機的開機指令。原機沒有開機指令時，依序選用 `auto`、`cool`、`heat_cool` 或其他可用模式。
- 防霉中或防霉後按開機，會回到防霉前的模式。從送風進入防霉時，回到最後一次計入的冷房、除濕或自動。
- 只記住模式，不改寫溫度、風量或擺風。

## 每台裝置的 19 個實體

下表以來源 `climate.office_unit` 為例。實際 ID 請以 HA 註冊表為準。

| 預設實體 | 功能 |
| --- | --- |
| `climate.ac_mildew_control_office_unit` | 模式、電源、調溫及原機支援的其他功能 |
| `sensor.ac_mildew_control_office_unit_operation_status` | 運轉狀態與指令進度 |
| `switch.ac_mildew_control_office_unit_mildew` | 是否自動防霉 |
| `number.ac_mildew_control_office_unit_mildew_minutes` | 下次防霉的分鐘數 |
| `number.ac_mildew_control_office_unit_mildew_threshold_minutes` | 防霉啟動門檻，累計製冷或除濕滿幾分鐘才防霉 |
| `number.ac_mildew_control_office_unit_shutdown_minutes` | 下次啟動關機倒數的分鐘數 |
| `number.ac_mildew_control_office_unit_adjust_step_minutes` | 倒數調整幅度，關機和防霉預設每次加減 60 分鐘 |
| `binary_sensor.ac_mildew_control_office_unit_drying` | 目前是否正在受管理的防霉送風 |
| `sensor.ac_mildew_control_office_unit_mildew_remaining` | 防霉剩餘分鐘，無倒數時為 0 |
| `sensor.ac_mildew_control_office_unit_shutdown_remaining` | 關機剩餘分鐘，無倒數時為 0 |
| `sensor.ac_mildew_control_office_unit_shutdown_timer` | 關機倒數的狀態與到期時間，格式同 HA 計時器 |
| `sensor.ac_mildew_control_office_unit_mildew_timer` | 防霉倒數的狀態與到期時間，格式同 HA 計時器 |
| `button.ac_mildew_control_office_unit_start_shutdown` | 開始或重新設定關機倒數 |
| `button.ac_mildew_control_office_unit_cancel_shutdown` | 取消關機倒數，保留當前運轉模式 |
| `button.ac_mildew_control_office_unit_pause_resume` | 暫停或繼續關機或防霉倒數，暫停時風扇不會自行停止 |
| `button.ac_mildew_control_office_unit_increase_timer` | 增加本次倒數時間 |
| `button.ac_mildew_control_office_unit_decrease_timer` | 減少本次倒數時間 |
| `button.ac_mildew_control_office_unit_stop_mildew` | 仍在防霉送風時立即停機 |
| `button.ac_mildew_control_office_unit_cancel_mildew` | 解除自動停機期限，繼續送風 |

## 關機與防霉倒數

關機倒數要在冷氣運轉時啟動。

在「設定 → 裝置與服務 → 空調防霉控制」打開目標冷氣的裝置頁。先看「關機剩餘時間」或「防霉剩餘時間」，同一台冷氣一次只會有一種倒數。

1. 「倒數調整幅度」預設為 60 分鐘，關機和防霉倒數共用。每台可自行設定 1 到 1439 的整數分鐘。只改幅度會保留這一輪的到期時間。
2. 按「增加倒數時間」或「減少倒數時間」。例如剩 40 分 20 秒時，按一次增加會變成 1 小時 40 分 20 秒。若剩餘時間不超過 60 分鐘，按一次減少 60 分鐘會被拒絕，原倒數繼續。
3. 暫停時也能加減，調整後維持暫停。按「暫停或繼續目前倒數」才會繼續。防霉暫停時風扇仍持續運轉。

**加減只影響這一輪**，兩個「下次」時長保持原值。「啟動關機倒數」會從按下的時間重新計時，想延長本次倒數請按「增加倒數時間」。

只有尚未到期、種類符合且沒有等待模式或關機回報的倒數可以調整。調整後的剩餘時間必須大於零、最多 24 小時，超出範圍會保留原時間。需要結束時，請明確選擇「取消關機倒數」、「停止防霉並關機」或「取消防霉倒數並繼續送風」。原機若先回報關機，整合會結束該輪倒數。加時不會重啟冷氣。

### 動作

目標都是本整合的 `climate` 實體。

| 動作 | 用途 |
| --- | --- |
| `ac_mildew_control.start_shutdown` | 以 `minutes` 開始或重新開始關機倒數。留空則使用已保存的時長 |
| `ac_mildew_control.adjust_timer` | 以 `minutes` 加減目前的倒數，範圍 −1439 到 1439 |
| `ac_mildew_control.cancel_timer` | 取消倒數並保留運轉。取消防霉後會繼續送風 |
| `ac_mildew_control.stop_mildew` | 停止防霉並關機。沒有在防霉時不做任何動作 |

`adjust_timer` 和 `cancel_timer` 可用 `timer` 指定 `shutdown` 或 `mildew`，避免關機倒數到期後誤改防霉時間。

```yaml
action: ac_mildew_control.start_shutdown
target:
  entity_id: climate.ac_mildew_control_office_unit
data:
  minutes: 30
```

## Dashboard 與自動化

將 `sensor.ac_mildew_control_office_unit_operation_status` 加入實體卡，將 `office_unit` 換成該房間實際使用的名稱。自動化請使用英文狀態值，畫面會依 HA 語言翻譯。

- `cool`、`heat`、`dry`、`auto`、`heat_cool`、`fan_only` 和 `off` 顯示原機模式。冷房模式不代表壓縮機正在運轉。
- `mildew` 表示由本整合管理的防霉送風，此時 Climate 顯示關機。一般送風是 `fan_only`。若需要穩定判斷防霉是否持續，請使用防霉的 Binary Sensor。
- `shutdown_pending` 表示已排定關機。查看 `actual_hvac_mode` 取得原機模式，查看 `shutdown_state` 或 `mildew_state` 區分執行中、暫停及閒置。剩餘分鐘數沿用兩個倒數 Sensor。
- 顯示順序為離線 `unavailable`、指令確認 `confirming` 或重試 `retrying`、控制異常 `error`、防霉、已排定關機、原機模式。略過防霉、風量及擺風提示僅列在 `control_issues`，避免遮蔽倒數。其他異常請核對 `last_error` 和 HA 維修通知。

兩個倒數感測器的狀態與 HA 計時器相同，為 `idle`、`active` 或 `paused`，並提供 `finishes_at` 和暫停時的 `remaining`。原本給計時器用的卡片，多半換成這兩個實體就能顯示。按鈕要改用上面的動作。

下列標準按鈕卡會對目前的倒數加減固定分鐘數。若希望改用每房的調整幅度，直接在實體卡加入「增加倒數時間」和「減少倒數時間」按鈕即可。

```yaml
type: horizontal-stack
cards:
  - type: button
    name: 減少 10 分鐘
    icon: mdi:timer-minus-outline
    tap_action:
      action: perform-action
      perform_action: ac_mildew_control.adjust_timer
      target:
        entity_id: climate.ac_mildew_control_office_unit
      data:
        minutes: -10
  - type: button
    name: 增加 30 分鐘
    icon: mdi:timer-plus-outline
    tap_action:
      action: perform-action
      perform_action: ac_mildew_control.adjust_timer
      target:
        entity_id: climate.ac_mildew_control_office_unit
      data:
        minutes: 30
```

## 不同機型的差異

- 原機沒有 `fan_only` 時，`mildew_supported` 為 false。防霉開關、門檻、時長、剩餘時間、運轉指示、停止及取消按鈕會顯示不可用。保留實體 ID 和偏好，仍能操作一般空調及定時關機。已在進行的防霉保留停止與取消途徑。
- 在冷氣實體 的屬性查看原機額外讀數。Local Daikin 例如 `outside_temperature`、`runtime_today`、`energy_today`。原機未提供的資訊不會自行推算，HA 和本整合保留欄位優先。
- 溫度必須符合原機回報的範圍與步階，雙溫度的下限不得高於上限。支援 0.5°C 的大金可設 25.5°C，步階為 1°C 的日立請設 25 或 26°C。合併指定模式與溫度時，若切換後新限制不再允許該溫度，會保留新模式並提示重新設定。

## 離線、重試與警示

### 何時會重試

送風、切換模式和關機指令送出後，先檢查回報。若沒有確認，等 30 秒再檢查。只有控制權和原機模式、變更時間、目標溫度及其他控制設定都沒有改變時，才自動重試一次。再等 30 秒仍未確認，就停止自動嘗試並提示。這段等待從服務呼叫返回後計算，設備通訊本身也需要時間。重試不會延長本輪防霉。

原機斷線、有人改動、控制權變動、重載或錯過重試時間，都會阻止補送舊指令。送風指令沒有成功，且期間沒有人改動時，會改送關機指令。關機也失敗時才回報錯誤。其他驗證失敗或明確被拒絕的手動服務要求會直接回報錯誤。風量、擺風與溫度設定不會反覆重送。HA 只能依照原機整合回報的狀態判定，無法直接量測實體冷氣或察覺設備未回報的操作。

### 離線或重啟之後

例如防霉原本預計凌晨 1 點結束，HA 或原機在 12 點 50 分離線，1 點 10 分才恢復。若離線前後都是送風，本整合視為同一輪並立即要求關機。若恢復後是冷房或其他模式，則保留運轉並解除防霉倒數。

- 完整重啟或原機重新連線會重設 HA 記錄的時間，所以本整合改以離線前後的模式判斷。只重新載入整合時，HA 仍保有原機的變動時間，若顯示期間換過模式，會解除舊倒數並提示 `session_changed`。
- 一般關機倒數會保留原期限。原機在錯過期限後才換成其他模式時，會略過這次關機並提示。每房同時只會有一種倒數，偏好、到期時間和暫停秒數分別保存在 HA Store 的 `ac_mildew_control.<entry_id>`。
- 每房的命令依序執行。原機有 HA 註冊識別時會跟隨改名，且不會轉向同 ID 的替換設備。未註冊來源只能靠實體 ID 辨識。

**有一個取捨。** 離線期間如果有人停掉防霉又重新開送風，整合看不到中間的變化，會照原倒數把這次送風關掉。

### 警示與檢查方式

在「開發者工具 → 狀態」選擇本整合冷氣。`pending_command` 是待確認的目標模式，`command_attempts` 是本次已送出次數，`command_check_at` 是下次核對時間。`last_error` 和 `control_issues` 列出最近與全部尚未解除的問題。關機與防霉的狀態及到期時間仍可查看 `shutdown_state`、`mildew_state`、`shutdown_finishes_at`、`mildew_finishes_at`。

| 警示 | 建議操作 |
| --- | --- |
| `temperature_changed` | 新模式下溫度限制不同，請依新範圍和步階再設定一次。 |
| `session_changed` | 無法辨認原來那一輪送風。若希望停機，請用本整合關機。 |
| `drying_skipped` | 原機沒有切到送風，已改為直接關機。下次防霉成功後自動清除。經常出現時請檢查送風模式。 |
| `shutdown_skipped` | 關機倒數到期時原機離線，恢復後模式不同，因此保留運轉。需要時請關機或重新倒數。 |
| `fan_unconfirmed` | 送風未確認，期間原機離線或有人改動，因此沒有自動關機。冷氣可能仍在運轉。核對模式和連線後再決定是否關機。 |
| `off_unconfirmed` | 未確認關機，請查看原機。必要時再次關機。 |
| `mode_unconfirmed` | 未確認切換模式，合併指定的溫度沒有送出。核對原機和原本的防霉期限。 |
| `fan_setting_unconfirmed` 或 `swing_setting_unconfirmed` | 風量或擺風不符，不影響到期關機。可取消指定該設定。 |
| `storage_unverified` | 無法確認儲存成功。此時關機會略過防霉。先檢查磁碟空間與權限，核對原機及倒數再操作。加減、取消或偏好變更失敗時，畫面保留修改前的值。 |

## 設定、移除與更新

- 在整合的「設定」調整模擬模式、自動模式是否計入、風量與擺風。倒數進行中不能切換模擬模式。
- 模擬模式會建立真正的 HA 實體，測試時請先不要加入場景、全屋自動化或 HomeKit 橋接。
- 移除前先結束倒數。防霉中請先按「停止防霉並關機」。移除整合不會關閉實機。
- 更新時若正在防霉，建議等這輪結束再重啟 HA。實體 ID、偏好和累計時間會保留。
