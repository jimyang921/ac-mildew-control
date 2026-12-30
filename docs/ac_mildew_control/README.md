# AC Mildew Control（空調防霉控制）2.0 Beta 8

V2 是 Home Assistant 自訂整合，Domain 為 `ac_mildew_control`。每台原始冷氣對應一個設定項目、一部虛擬裝置和 19 個實體。原廠整合繼續連接硬體。已在 HA Core 2026.12.3 測試。

**家中已有 AC Control V1 時**，保留原本的 Template Blueprint、Package、房間管理腳本和 Apple 家庭配件。V2 預設開啟模擬模式，請先用此模式測試。

**僅限從舊 Domain `ac_control` 移轉的 V2 測試者**，請勿同時安裝兩個版本的自訂整合。若尚未建立 V2 設定項目，只需替換自訂整合目錄。若已有 V2 設定項目，請先備份並記錄偏好及引用，結束倒數後再用舊版介面移除該項目，換好目錄並重新啟動 HA Core 後再新增。不同 Domain 之間不會自動搬移設定。不要改動 V1 的 `blueprints/template/JimHome/ac_control.yaml` 或 `packages/ac_control.yaml`。

## Beta 8：從 V1 搬移 Dashboard

新增兩個倒數感測器和三個動作，讓原本給 V1 計時器用的卡片可以直接改接 V2。控制冷氣和防霉的邏輯與 Beta 7 相同。

- `sensor.…_shutdown_timer` 和 `sensor.…_mildew_timer` 的狀態與 HA 計時器相同，為 `idle`、`active` 或 `paused`，並提供 `finishes_at` 和暫停時的 `remaining`。`climate_entity` 指出所屬的 V2 冷氣。
- `ac_mildew_control.start_shutdown` 以指定的 `minutes` 開始或重新開始關機倒數。留空則使用已保存的時長，不會改寫設定。
- `ac_mildew_control.cancel_timer` 取消倒數並保留運轉，可用 `timer` 指定 `shutdown` 或 `mildew`。
- `ac_mildew_control.stop_mildew` 停止防霉並關機，沒有在防霉時不做任何動作。
- V2 冷氣新增 `mildew_duration`、`mildew_remaining`、`shutdown_remaining`、`mildew_timer` 和 `shutdown_timer` 屬性，名稱與 V1 相同。

三個動作的目標都是 V2 的 `climate` 實體。

```yaml
action: ac_mildew_control.start_shutdown
target:
  entity_id: climate.ac_mildew_control_office_unit
data:
  minutes: 30
```

## Beta 7：製冷滿 10 分鐘才防霉

短暫開機就關機時，不再吹滿 120 分鐘。V2 會累計冷房與除濕的時間，**達到「防霉啟動門檻」（預設 10 分鐘）後，關機時才防霉**。沒達到就直接關機，時間留到下次繼續累計。

例如連續三次各開冷房 4 分鐘，前兩次直接關機，第三次累計 12 分鐘，就會防霉。

### 哪些時間會累計

| 冷氣 | 會累計 | 不累計 |
| --- | --- | --- |
| 會回報實際運轉狀態（`hvac_action`） | 實際製冷與除濕 | 暖房、除霜、送風、待機 |
| 不會回報 | 冷房與除濕模式，以及有勾選的自動 | 暖房、送風、沒勾選的自動 |

- V2 會自動判斷是哪一種。原機至少回報過一次製冷或除濕，才視為會回報。
- 不會回報的冷氣，累計的是**模式開啟的時間**，不代表壓縮機一直在運轉。
- 關機時只看累計時間，不看當下的模式。冷房 20 分鐘後切到送風 5 分鐘再關機，仍會防霉。

### 什麼時候歸零

- 防霉吹到期，並確認原機已關機。
- 自己開送風或暖房，連續吹滿「下次防霉時長」。中途製冷、關機、待機、離線或 HA 重啟就從頭計時。

按「停止防霉並關機」、「取消防霉倒數並繼續送風」，或防霉途中重新開冷房，都不會歸零。**取消防霉後若很快又按關機，會重新防霉**，想立即停機請按「停止防霉並關機」。

### 不確定時會防霉

運轉中 HA 重啟、原機離線，或剛升級、剛加入時冷氣已在運轉，V2 不知道實際運轉多久。這時 `mildew_time_reliable` 為 `false`，下次關機會照樣防霉，吹完後恢復正常累計。

### 查看目前狀態

V2 冷氣的屬性新增 `mildew_accumulated_minutes`（累計分鐘）、`mildew_time_reliable`、`mildew_basis`（`action` 或 `mode`）。`will_dry` 表示現在關機是否會防霉。

## Beta 6 改了什麼

以下情況在 Beta 5 可能讓冷氣或風扇一直開著，Beta 6 改為盡量關機。

| 情況 | Beta 6 的處理 |
| --- | --- |
| 防霉中原機短暫離線，或 HA 重新啟動 | 離線前後都是送風就視為同一輪，保留原倒數。已過期則立即要求關機。 |
| 關機倒數到期時原機離線 | 恢復連線後模式不變就補做關機或防霉。模式不同則保留運轉，並提示 `shutdown_skipped`。 |
| 原機沒有切到送風 | 重試一次後改為直接關機，並提示 `drying_skipped`。 |
| 剛按開機或換模式，原機還沒回報就按關機 | 若原機仍回報關機或防霉送風，一律送出關機。原機若隨後才回報開機，30 秒後再補送一次。 |
| HA 無法寫入儲存空間 | 略過防霉，直接關機。 |

**有一個取捨。** 如果 HA 或原機離線時，有人用遙控器停掉防霉又重新開送風，V2 看不到中間的變化，會照原倒數把這次送風關掉。

## 日常操作

### 開機會回到哪個模式

- 一般關機後，V2 優先轉送原機的 `climate.turn_on`。模擬模式或沒有原生開機服務的冷氣，依序選用支援的 `auto`、`cool`、`heat_cool` 或其他可用模式。
- 例如從除濕進入防霉，等原機確認送風後，V2 會保存原來的 `dry`。防霉中或結束後按 V2 開機，會優先回到除濕。記憶只涵蓋模式，不改寫原機的溫度、風量或擺風。直接操作原始冷氣不會經過這個功能。
- 從送風進入防霉時，記住的是最後一次計入的冷房、除濕或自動，避免下次開機只送風。從暖房進入則回到暖房。
- 明確選擇其他模式優先。確認新模式後即解除舊記憶。模擬與實控分開保存，舊版已完成的防霉無法回推當時模式。

### 在 Dashboard 顯示運轉狀態

將 `sensor.ac_mildew_control_office_unit_operation_status` 加入實體卡，將 `office_unit` 換成該房間實際使用的名稱。自動化請使用英文狀態值，畫面會依 HA 語言翻譯。

- `cool`、`heat`、`dry`、`auto`、`heat_cool`、`fan_only` 和 `off` 顯示原機模式。冷房模式不代表壓縮機正在運轉。
- `mildew` 表示由 V2 管理的防霉送風，此時 Climate 顯示關機。一般送風是 `fan_only`。若需要穩定判斷防霉是否持續，請使用既有的防霉 Binary Sensor。
- `shutdown_pending` 表示已排定關機。查看 `actual_hvac_mode` 取得原機模式，查看 `shutdown_state` 或 `mildew_state` 區分執行中、暫停及閒置。剩餘分鐘數沿用兩個倒數 Sensor。
- 顯示順序為離線 `unavailable`、指令確認 `confirming` 或重試 `retrying`、控制異常 `error`、防霉、已排定關機、原機模式。略過防霉、風量及擺風提示僅列在 `control_issues`，避免遮蔽倒數。其他異常請核對 `last_error` 和 HA 維修通知。

### 不同機型的操作差異

- 原機沒有 `fan_only` 時，`mildew_supported` 為 false。防霉開關、門檻、時長、剩餘時間、運轉指示、停止及取消按鈕會顯示不可用。保留實體 ID 和偏好，仍能操作一般空調及定時關機。已在進行的防霉保留停止與取消途徑。
- 在 V2 Climate 的屬性查看原機額外讀數。Local Daikin 例如 `outside_temperature`、`runtime_today`、`energy_today`。原機未提供的資訊不會自行推算，HA 和 V2 保留欄位優先。
- 溫度必須符合原機回報的範圍與步階，雙溫度的下限不得高於上限。支援 0.5°C 的大金可設 25.5°C，步階為 1°C 的日立請設 25 或 26°C。合併指定模式與溫度時，若切換後新限制不再允許該溫度，會保留新模式並提示重新設定。

## 從 Beta 7 升級到 Beta 8

保留原有 17 個實體、偏好、累計時間和倒數，新增兩個倒數感測器。

## 從 Beta 6 升級到 Beta 7

- 保留原有 16 個實體、偏好和倒數，新增「防霉啟動門檻」。進行中的防霉照原期限完成。
- 「自動」是否要防霉沿用原本的選擇。**冷房和除濕改為固定計入**，以前取消勾選的也一樣。若不想防霉，請關閉「自動防霉」。
- 升級時冷氣若正在運轉，下次關機會照樣防霉。已關機的從 0 開始累計。

## 從 Beta 1 至 Beta 5 升級

V2 會核對原始冷氣回報，防止舊倒數誤關新送風。無法確認指令時請查看「設定 → 系統 → 維修」和 V2 冷氣的「開發者工具 → 狀態」屬性。**如果升級前還在防霉送風，請等這輪結束再更新。** Beta 1 至 3 沒有保存送風開始時間，V2 遇到無法辨認的實機送風會保留運轉、解除舊倒數並提示。

Beta 3 將新裝置的「倒數調整幅度」從 10 分鐘改為 60 分鐘。已有設定的裝置會保留原值，想改為每次一小時，可在裝置頁直接輸入 60。關機倒數與防霉運轉的預設時長仍分別是 60 和 120 分鐘。

已使用 `ac_mildew_control` 的家庭可保留原本的設定項目、實體 ID 和偏好。先備份，更新整個 `custom_components/ac_mildew_control/` 目錄，確認包含 `services.yaml`、`alerts.py`、`feedback.py`、`temperature.py` 和 `usage.py`。若家中有倒數正在執行或暫停，建議等關機和防霉都結束，再於方便的時段重啟 HA Core。從 Beta 1 升級會保留 12 個實體，新增 7 個。從 Beta 2 至 4 升級會保留 15 個，新增 4 個。從 Beta 5 或 6 升級會保留 16 個，新增 3 個。無須刪除重加或另建 Timer。若少了運轉狀態，先核對檔案版本和 HA Core 上次啟動時間。

## 第一次安裝

1. 備份 HA。解壓縮 `AC-Mildew-Control-2.0.0-beta.8.zip`，將其中的 `custom_components/ac_mildew_control/` 放到 HA 的 `/config/custom_components/ac_mildew_control/`。確認該目錄下可直接看到 `manifest.json`，保留其他整合及原有 Package。
2. 若已經由 Git 切到含有新版的分支，檔案已就位，跳過複製。若新增整合清單尚未出現「空調防霉控制」，請在方便的時段重新啟動 HA Core。初次手動安裝後，HA 可能要等到重啟才重新掃描。重啟期間橋接服務可能暫時無法使用。
3. 前往「設定 → 裝置與服務 → 新增整合」，依介面語言搜尋 **空調防霉控制** 或 **AC Mildew Control**。選原廠提供的 climate 實體，例如 `climate.office_unit`。不要選舊版控制實體。輸入房間名稱，例如「書房」。
4. 保持「模擬模式」開啟。依機型挑選風量和擺風，兩者都可留空。冷房和除濕固定計入。原機不會回報實際運轉狀態時，可選擇自動模式是否也要防霉，預設開啟，若主要用於暖房可以關閉。原機沒有送風模式時，關機不會啟動防霉。
5. 在新裝置頁面調整「自動防霉」、「防霉啟動門檻」、「下次防霉時長」和「下次關機倒數時長」。預設啟用防霉 120 分鐘，關機倒數預設 60 分鐘，兩項均可設 1 到 1440 的整數分鐘。門檻預設 10 分鐘，可設 0 到 120，設為 0 時只要製冷過就防霉。每房獨立保存。日後新增另一台冷氣可再次加入整合，不需要另建 Helper、Timer、腳本或自動化。

## 與 V1 並存測試

模擬模式只讀取原機的能力、環境讀值和起始模式。虛擬冷氣自行維護模式、設定溫度和倒數，在模擬中操作不會呼叫原機服務。模擬模式仍會在 HA 建立真正的實體，測試時避免將它們加入既有場景、全屋自動化和 HomeKit Bridge。若其他家庭的橋接器自動納入所有 climate 實體，請先確認排除規則。

- 舊版繼續控制既有冷氣、面板、睡眠、離家、定時和 Apple 家庭。舊版開關與 Timer 不會同步成新版偏好。
- 新版預設使用獨立前綴 `ac_mildew_control_`。例如來源是 `climate.office_unit`，新實體預設為 `climate.ac_mildew_control_office_unit`。HA 可能在 ID 已存在時自動加尾碼。模擬時冷氣屬性 `preview` 為 `true`。
- 裝置預設名稱依 HA 系統語言顯示，例如「書房 · 空調防霉控制 · 模擬模式」或「書房 · AC Mildew Control · Preview」。停用模擬後會移除最後的模式標記，19 個實體的 ID 都會保留。
- 如果目前的舊版控制實體透過 `source_climate` 指向該原機，新版設定精靈會阻止啟用實控。送出實機命令前也會再次確認來源身分和其他控制器。這些檢查無法偵測所有第三方腳本、實體遙控器或原廠 App。
- 不要為測試改名、刪除或重新配對既有 Apple 家庭配件。跨整合遷移時，沿用 entity_id 或 unique_id 仍無法保證保留 HomeKit 的配件識別。正式移轉前需另作規劃。

## 調整正在執行的倒數

在「設定 → 裝置與服務 → 空調防霉控制」打開目標冷氣的裝置頁。先看「關機剩餘時間」或「防霉剩餘時間」，同一台冷氣一次只會有一種倒數。

1. 「倒數調整幅度」預設為 60 分鐘，關機和防霉倒數共用。每台可自行設定 1 到 1439 的整數分鐘。只改幅度會保留這一輪的到期時間。
2. 按「增加倒數時間」或「減少倒數時間」。例如剩 40 分 20 秒時，按一次增加會變成 1 小時 40 分 20 秒。若剩餘時間不超過 60 分鐘，按一次減少 60 分鐘會被拒絕，原倒數繼續。
3. 暫停時也能加減，調整後維持暫停。按「暫停或繼續目前倒數」才會繼續。防霉暫停時風扇仍持續運轉。

**加減只影響這一輪**，兩個「下次」時長保持原值。「啟動關機倒數」會從按下的時間重新計時，想延長本次倒數請按「增加倒數時間」。

只有尚未到期、種類符合且沒有等待模式或關機回報的倒數可以調整。調整後的剩餘時間必須大於零、最多 24 小時，超出範圍會保留原時間。需要結束時，請明確選擇「取消關機倒數」、「停止防霉並關機」或「取消防霉倒數並繼續送風」。原機若先回報關機，整合會結束該輪倒數。加時不會重啟冷氣。

### 在開發者工具或腳本中指定分鐘數

於「開發者工具 → 動作」選擇「調整倒數時間」。目標請選 V2 的 `climate` 實體。將範例中的實體 ID 換成自己的 V2 實體。每次可指定 −1439 到 1439 之間的非零整數分鐘，與按鈕的調整幅度無關。

**只延長關機倒數 30 分鐘**

```yaml
action: ac_mildew_control.adjust_timer
target:
  entity_id: climate.ac_mildew_control_office_unit
data:
  timer: shutdown
  minutes: 30
```

**只縮短防霉倒數 10 分鐘**

```yaml
action: ac_mildew_control.adjust_timer
target:
  entity_id: climate.ac_mildew_control_office_unit
data:
  timer: mildew
  minutes: -10
```

省略 `timer` 或填 `current` 會調整執行當下的倒數。排程或可能延遲的指令建議指定 `shutdown` 或 `mildew`，避免關機倒數到期後誤改防霉時間。V2 自行管理倒數，調整時請使用上述動作，V1 的 `timer.change` 和 `script.timer_adjust1` 繼續使用原本的 Timer。

### Dashboard 範例

下列標準按鈕卡會對目前的倒數加減固定分鐘數。若希望改用每房的調整幅度，直接在實體卡加入新增的兩個按鈕即可。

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

## 五分鐘驗收

1. 從新版裝置頁進入模擬冷氣，開啟自動防霉，把防霉、關機倒數、調整幅度與防霉啟動門檻都設為 1 分鐘，再選冷房。
2. 按「啟動關機倒數」，確認剩餘時間出現。先暫停，加 1 分鐘再減 1 分鐘。確認回到原本剩餘時間而且仍為暫停，再按一次繼續。
3. 約一分鐘後，新版應顯示關機，防霉運轉中為開，模擬實際模式為 `fan_only`。在防霉中各按一次增加與減少，確認剩餘時間回到原值。約一分鐘後，防霉應結束。原始冷氣、舊版及 Apple 家庭的狀態不應因上述操作而改變。
4. 重新選冷房，等超過 1 分鐘再關機。防霉中按「停止防霉並關機」會立即結束。若改按「取消防霉倒數並繼續送風」，則會持續送風，後續需自行關機。
5. 關閉自動防霉，重新選冷房再關機，應直接停機。最後恢復希望保留的偏好。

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

## 控制原理與重啟恢復

### 從關機到防霉結束

1. 一般關機與定時關機使用同一流程。符合防霉條件時，V2 先保存這輪的到期時間並讀回核對，確認成功才切送風。只在資料變動時寫入，沒有每秒輪詢。
2. 原始冷氣回報送風後，V2 記住原機的模式變動時間。防霉期間 V2 顯示 `off`，在 `actual_hvac_mode` 可看到 `fan_only`。重複送出一般關機不會中斷防霉。要提前結束請按「停止防霉並關機」。
3. 已符合設定的風量和擺風不重複送出。約 35 秒後再核對一次，不符合時提示，防霉到期時間維持不變。若原機送風時固定低風，可在整合設定中將風量留空。
4. 一次指定「冷房＋25°C」時，先等原機確認冷房，才解除防霉並送出 25°C。若切換未確認且原機仍是同一輪送風，保留原到期時間。只調溫度也保留防霉倒數。
5. 到期時重新核對原機，確認是同一輪送風才要求關機。若原機未回報關機，進入等待確認，停止重試後仍會呈現原始冷氣的實際模式。

### 何時會重試

送風、切換模式和關機指令送出後，先檢查回報。若沒有確認，等 30 秒再檢查。只有控制權和原機模式、變更時間、目標溫度及其他控制設定都沒有改變時，才自動重試一次。再等 30 秒仍未確認，就停止自動嘗試並提示。這段等待從服務呼叫返回後計算，設備通訊本身也需要時間。重試不會延長本輪防霉。

原機斷線、有人改動、控制權變動、重載或錯過重試時間，都會阻止補送舊指令。送風指令沒有成功，且期間沒有人改動時，會改送關機指令。關機也失敗時才回報錯誤。其他驗證失敗或明確被拒絕的手動服務要求會直接回報錯誤。風量、擺風與溫度設定不會反覆重送。HA 只能依照原機整合回報的狀態判定，無法直接量測實體冷氣或察覺設備未回報的操作。

### 重啟後仍然送風

例如防霉原本預計凌晨 1 點結束，HA 或原機在 12 點 50 分離線，1 點 10 分才恢復。若離線前後都是送風，V2 視為同一輪並立即要求關機。若恢復後是冷房或其他模式，則保留運轉並解除防霉倒數。

- 完整重啟或原機重新連線會重設 HA 記錄的時間，所以 V2 改以離線前後的模式判斷。只重新載入整合時，HA 仍保有原機的變動時間，若顯示期間換過模式，會解除舊倒數並提示 `session_changed`。
- 一般關機倒數會保留原期限。原機在錯過期限後才換成其他模式時，會略過這次關機並提示。每房同時只會有一種倒數，偏好、到期時間和暫停秒數分別保存在 HA Store 的 `ac_mildew_control.<entry_id>`。
- 每房的命令依序執行。原機有 HA 註冊識別時會跟隨改名，且不會轉向同 ID 的替換設備。未註冊來源只能靠實體 ID 辨識。

### 警示與檢查方式

在「開發者工具 → 狀態」選擇 V2 冷氣。`pending_command` 是待確認的目標模式，`command_attempts` 是本次已送出次數，`command_check_at` 是下次核對時間。`last_error` 和 `control_issues` 列出最近與全部尚未解除的問題。關機與防霉的狀態及到期時間仍可查看 `shutdown_state`、`mildew_state`、`shutdown_finishes_at`、`mildew_finishes_at`。

| 警示 | 建議操作 |
| --- | --- |
| `temperature_changed` | 新模式下溫度限制不同，請依新範圍和步階再設定一次。 |
| `session_changed` | 無法辨認原來那一輪送風。若希望停機，請用 V2 關機。 |
| `drying_skipped` | 原機沒有切到送風，已改為直接關機。下次防霉成功後自動清除。經常出現時請檢查送風模式。 |
| `shutdown_skipped` | 關機倒數到期時原機離線，恢復後模式不同，因此保留運轉。需要時請關機或重新倒數。 |
| `fan_unconfirmed` | 送風未確認，期間原機離線或有人改動，因此沒有自動關機。冷氣可能仍在運轉。核對模式和連線後再決定是否關機。 |
| `off_unconfirmed` | 未確認關機，請查看原機。必要時再次關機。 |
| `mode_unconfirmed` | 未確認切換模式，合併指定的溫度沒有送出。核對原機和原本的防霉期限。 |
| `fan_setting_unconfirmed` 或 `swing_setting_unconfirmed` | 風量或擺風不符，不影響到期關機。可取消指定該設定。 |
| `storage_unverified` | 無法確認儲存成功。此時關機會略過防霉。先檢查磁碟空間與權限，核對原機及倒數再操作。加減、取消或偏好變更失敗時，畫面保留修改前的值。 |

## 設定、移除與復原

使用「空調防霉控制」設定項目的「設定」調整模擬模式、自動模式是否計入、風量與擺風。倒數執行或暫停中不能切換模擬模式。只有確認原機沒有由舊版控制、沒有其他自動化衝突時，才適合停用模擬。停用後指令會操作實機，模擬期間的操作不會重播。

移除前先確認倒數已取消或結束，實控模式下若希望停止送風，先按「停止防霉並關機」。刪除新版設定項目會移除新版實體和每房儲存資料，不會主動關閉實機，也不會清理其他面板和自動化的引用。若要完整移除新版，先移除所有新版設定項目，再移除自訂整合資料夾並重啟 HA。不要直接修改 `.storage`。

這是手動安裝的測試版，沒有發布至 HACS。未測試其他 HA 版本、所有冷氣廠牌或 Apple 家庭跨整合遷移。送風有助於吹乾機內，無法保證不發霉。
