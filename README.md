# AC Mildew Control（空調防霉控制）

<img src="custom_components/ac_mildew_control/brand/icon.png" alt="AC Mildew Control" width="96">

Home Assistant 自訂整合。冷氣製冷或除濕一段時間後，關機時先送風吹乾機內，再真正關機。

- **短開不防霉**：累計製冷或除濕滿 10 分鐘才會防霉，門檻可調。
- **對外就是一台冷氣**：防霉送風時顯示「關機」，適合搭配 Dashboard、自動化和 Apple 家庭。
- **避免冷氣沒人關**：會核對關機結果、重試一次。原機離線或 HA 重啟後，會接續原本的倒數。
- **定時關機**：每台獨立倒數，可暫停、加減時間。
- **先模擬再上線**：預設為模擬模式，不會對冷氣送出指令。

送風有助於吹乾機內，無法保證不發霉。

> **English.** A Home Assistant custom integration that wraps an existing `climate` entity. After enough cooling or dehumidifying, turning the unit off first runs fan-only mode to dry the coil, then powers it off. The proxy climate reports `off` while drying. The interface is available in English and Traditional Chinese. New rooms start in simulation mode and send no commands.

## 使用條件

| 項目 | 需求 |
| --- | --- |
| Home Assistant | 2026.12.3 以上。較舊版本未測試，可能無法載入 |
| 冷氣 | 已由品牌整合接入 HA，並有 `climate` 實體。本整合不直接連接硬體 |
| 送風模式 | 原機要支援 `fan_only` 才能防霉。不支援時仍可一般控制和定時關機 |

## 安裝

### HACS（HA 2026.11 起內建為 Marketplace）

1. 在 HACS 的自訂儲存庫加入 `https://github.com/jimyang921/ac-mildew-control`，類型選 Integration。
2. 安裝「AC Mildew Control」，然後重新啟動 Home Assistant。

### 手動安裝

1. 下載 Release 的 ZIP，將 `custom_components/ac_mildew_control/` 放到 HA 的 `/config/custom_components/`。
2. 確認該目錄下直接看得到 `manifest.json`，然後重新啟動 Home Assistant。

## 開始使用

1. 到「設定 → 裝置與服務 → 新增整合」，搜尋「空調防霉控制」。
2. 選品牌整合提供的冷氣實體，輸入房間名稱。
3. 先保持「模擬模式」開啟，選好防霉的風量和擺風。
4. 在裝置頁調整「防霉啟動門檻」、「下次防霉時長」和「下次關機倒數時長」。
5. 試過沒問題，再到整合的「設定」關閉模擬模式。

**之後請用新的冷氣實體關機。** 用遙控器、原廠 App 或品牌整合的實體關機，會直接停機、不防霉。

每台冷氣重複一次以上步驟。同一台冷氣只能由一個控制器管理。如果已有其他範本包裝同一台，整合會拒絕啟用實控。

## 更多說明

- [使用手冊](docs/guide.md)：累計規則、倒數、Dashboard、警示排除
- [變更紀錄](CHANGELOG.md)
- [開發與測試](CONTRIBUTING.md)

## 授權

[MIT](LICENSE)
