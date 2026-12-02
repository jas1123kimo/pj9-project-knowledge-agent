# pj9-project-knowledge-agent

PJ9 專案知識助理（Project Knowledge Agent）把新需求逐項對照歷史韌體專案，產出規格對照表（Requirement Matrix）。每個判定都會說明理由、列出已搜尋的專案，並保留能查到的規格、程式、測試和舊問題來源。

## 跑一次

需要 Python 3.10 以上。預設流程只使用標準函式庫，可離線執行。

```sh
python3 main.py
python3 -m unittest discover -s tests -v
```

預設示範有四筆需求。終端機會印出「可沿用 1、需修改 1、待釐清 1、缺少對應功能 1」及本次輸出目錄。開啟該目錄中的 `matrix.md` 看建議，或開啟 `trace.json` 查看逐筆證據、候選專案與排除清單。報告中的檔案行號以 `archive/` 為起點。

## 跟著一筆 DMA 需求看程式

1. 新案的 R2 要求 SIM-A 單筆搬移 **8192 bytes**。程式先按控制器篩出 `core_a`，再用功能鍵 `dma_transfer` 找相關紀錄。
2. 舊客戶當初只要求 2048 bytes。舊規格記載可達 4096，韌體常數 `MAX_DMA_BYTES` 也是 4096，歷史測試記錄 4096 可接受、4097 被拒絕。這三個來源一起支持現有上限。
3. 報告將 R2 列為「需修改」，並找出 **BUG-A17**。舊版曾把過大的傳輸長度截短，因此修改後應補測 8192 與 8193 bytes。
4. `core_b` 雖然支援 16384 bytes，使用的是 SIM-B。它會出現在排除清單中。

另外三筆需求展示其他結果。R1 要求讀取可嘗試 3 次，舊版上限為 4，可沿用。R3 要求 32 筆佇列，舊規格寫 64，但韌體與測試都只有 32，因此先交由工程師釐清。R4 要求兩份 journal，同控制器的歷史資料查不到此功能，因此列為缺口。

## 資料與判定方式

- `examples/new_requirements.json` 包含目標控制器及多筆需求。每筆指定唯一 ID、功能鍵、最低所需容量及單位。
- `archive/<project>/` 內的 `project.json` 記錄控制器。其餘檔案保存歷史需求、規格、Python 韌體容量模型、邊界測試紀錄，以及選用的錯誤與解法。程式會從語法樹讀取規格指向的整數常數。自動測試另外載入範例模型，重播每筆邊界案例。
- 分析保留同控制器的所有候選專案。只有規格、程式與通過的邊界紀錄一致時，才依容量判定可沿用或需修改。若完全沒有同控制器的歷史專案，列為待釐清。
- 範例使用合成資料，支援「現有容量至少要達到需求值」的整數限制。單位與功能鍵須一致。延遲上限、自由文字語意與實體晶片驗證超出這個示範的範圍。

## 使用 OpenAI API 產生審查筆記

```sh
python3 main.py --requirements examples/new_requirements.json --archive archive --out output
python3 main.py --model gpt-4.1-mini
```

第一個指令在本機比對資料。第二個指令會從環境變數 `OPENAI_API_KEY` 讀取金鑰，將本次需求、判定及檢索到的歷史證據送到 OpenAI Responses API，由 GPT 撰寫繁體中文審查筆記 `model-note.md`。判定及來源可在同一目錄的 `trace.json` 查閱。
