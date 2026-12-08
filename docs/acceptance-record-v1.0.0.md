# v1.0.0 最終RC 実機受入記録

- 文書状態: 正式記録（製品責任者承認済み、2026-12-08）
- 対象: open.Yellow.os Portable System Creator v1.0.0 最終リリース候補
- 実施: TOSHIO（製品責任者） / 記録作成: Nagi（OpenClaw） / 評価: ChatGPT（PASS、製品責任者の報告に基づく）
- 本記録はタグ作成・GitHub Release公開を意味しない。

## 1. 対象

| 項目 | 値 |
| --- | --- |
| Repository | `openyellowos/oyo-portable-system-creator` |
| Version | `1.0.0`（RC、記録時点でタグ未作成） |
| Commit | `1b7d9b3cb704a520927a2ecdc30d9bc0b9ac8b12` |
| Architecture | `amd64` |
| Maintainer | `open.Yellow.os Team <solution92001@gmail.com>` |
| `.deb` SHA-256 | `f59d45399a5ddff910a85f529a5d220470b651d3a7348636afc096ef8d71f23e` |
| `.deb` size | 44,134 bytes |
| RC archive SHA-256 | `a917dc5575c767327a5df423c05a5b699f7476fbf89cee2764fd5d6efec19458` |
| RC build run | https://github.com/openyellowos/oyo-portable-system-creator/actions/runs/47819920945 |
| main CI run | https://github.com/openyellowos/oyo-portable-system-creator/actions/runs/47819796557 |

RCは承認済みmainの固定SHAから標準環境（`build-rc.yml`）でビルドした。テストは241件すべて成功（skipなし）。

## 2. 試験環境

| 項目 | 値 |
| --- | --- |
| 実施期間 | 2026-12-07 〜 2026-12-08 |
| OS | open.Yellow.os 26.10 Kerria Beta2.4（開発版） |
| ベースOS | Debian 13.8 |
| Kernel | `6.12.118+deb13-amd64` |
| Architecture | amd64 |
| コピー元 root | btrfs |
| 内蔵ディスク | SAMSUNG MZNTY128HDHP-00007 |
| 試験用USB | TS128GESD310C |
| USB容量 | 119.2 GiB |
| USBシリアル | 51291284I91669860005 |

## 3. 成果物・CIの照合

| 照合項目 | 結果 |
| --- | --- |
| main SHA = 承認済み `1b7d9b3...` | 一致（2026-12-08 再確認） |
| main CI | success（run 47819796557） |
| RCビルド | success（run 47819920945、head `1b7d9b3...`） |
| テスト | 241 tests OK（skipなし） |
| manifest commit / version / tag | `1b7d9b3...` / `1.0.0` / `v1.0.0` |
| 5資産のSHA-256 | manifestと全一致（再計算） |
| `.deb` メタデータ | Version 1.0.0 / amd64 / Maintainer一致 |
| `v1.0.0` タグ・Release | 不存在（最新は `v0.6.2`） |

## 4. 試験項目と結果

| ID | 試験項目 | 結果 |
| --- | --- | --- |
| — | RCアーカイブ・deb・manifest照合 | PASS |
| — | RCインストール | PASS |
| T0 | GUI・Polkit・非破壊診断 | PASS |
| T1 | 非暗号化USB作成 | PASS |
| T2 | 非暗号化UEFI起動・再起動・永続化 | PASS |
| T2b | 非暗号化Legacy BIOS起動・データ保持 | PASS |
| T3 | LUKS2暗号化USB作成 | PASS |
| T4 | LUKS2 UEFI起動・再起動・永続化 | PASS |
| T5 | LUKS2 Legacy BIOS起動・データ保持 | PASS |
| T6 | CLI create（dry-run・拒否・作成） | PASS |
| T7 | キャンセル・リソース解放 | PASS |
| T8 | 内蔵システムディスク拒否 | PASS（拒否試験のみ） |

試験範囲内で製品不具合は確認されず、試験中のソースコード修正もない。

## 5. 重要確認結果

### 5.1 LUKS2 source preflight と実起動

- source preflight に必要な5ファイルの存在を確認。
- 権限: `usr/share/initramfs-tools/conf-hooks.d/cryptsetup` は 644、他の4ファイルは 755。
- UEFI・Legacy BIOS の両方でパスフレーズ入力画面が正常に表示され、入力後に正常起動した。
- 再起動前後、およびUEFI→Legacy BIOSの起動方式変更後で、永続化試験ファイルのSHA-256が一致した。

### 5.2 CLI 安全性

| 操作 | 結果 |
| --- | --- |
| `create --dry-run` | exit=0、非破壊 |
| `--yes` なし | exit=2（拒否） |
| `--force` 単独 | exit=2（`--yes` 要件は維持） |
| `--yes` 指定 | 作成完了、exit=0 |

dry-runおよび拒否試験の前後で、LUKS領域のUUIDとパーティション構成に変化がないことを確認した。ディスク全セクタの比較は実施していない。

### 5.3 キャンセルとリソース解放

- LUKS2有効、全体進捗46%・コピー進捗14%の時点でGUIからキャンセルした。
- E123とクリーンアップ完了を表示。
- 残存マウント、暗号化マッパー、作業ディレクトリ、USB上のswap、PSCによるサスペンド抑止はいずれも残存しないことを確認した。

### 5.4 内蔵ディスク保護

- 内蔵btrfsシステムディスクをCLI dry-runで指定し、`E203: システムディスクは指定できません`（exit=203）で拒否された。
- 本項は拒否試験のみのPASSであり、他の保護経路の実機試験を意味しない。

### 5.5 dpkg -V のドキュメント欠落報告

- `dpkg -V` がドキュメント欠落を報告したが、OS側 `99mmdebstrap` の `path-exclude` 設定によるものであり、deb内には必要なドキュメントが含まれることを確認した。製品不具合ではない。

## 6. 範囲・未検証事項

- 受入環境は **Kerria Beta2.4（開発版）**。公開済みISOでの試験ではない。
- 公開ISO固有の環境差分（追加パッケージ、`path-exclude` 等）による**製品動作への影響は未検証**であり、影響が環境差分だけに限定できるとは断定しない。
- btrfs degraded環境の実機試験は安全上の理由から未実施。
- CLI `backup` のE2Eは対象外（正式サポート範囲外）。
- 電源断・SIGKILL時の復旧は対象外。
- CLIで作成したUSBは作成・構成・解放を確認。個別の起動試験は未実施。
- T8は内蔵ディスク拒否試験のみ。
- CLI拒否試験の非破壊性はLUKS UUID・パーティション構成の一致で確認。全セクタ比較は未実施。
- USBへの書込みは実施者が担当し、Nagiは破壊操作を実施していない。

## 7. 受入判定

**PASS（正式受入として採用）**

- 承認済みmain `1b7d9b3...` から標準環境でビルドしたRCそのもの（`.deb` SHA-256一致）を実機へ導入し、コミット・成果物・CIが一致することを確認した。
- 正式サポート範囲（非暗号化/LUKS2、UEFI/Legacy BIOS、GUI/CLI create、安全拒否、キャンセル）を網羅するT0〜T7、およびT8（内蔵ディスク拒否試験のみ）がPASSした。非暗号化USBのLegacy BIOS起動も最終RCでPASSし、旧版実績への依存は解消した。
- 公開ISO固有の環境差分は未検証の残存リスクとして記録し、製品責任者が受容した。公開済みISOでの全実機試験再実施は、タグ作成前の必須条件としない。
- 今後、Kerriaの正式版ISOを作成した際に、PSCのスモークテストを実施する方針とする。

## 8. 証跡

- RC build: https://github.com/openyellowos/oyo-portable-system-creator/actions/runs/47819920945
- main CI: https://github.com/openyellowos/oyo-portable-system-creator/actions/runs/47819796557
- RC artifact: `rc-v1.0.0-1b7d9b3cb704a520927a2ecdc30d9bc0b9ac8b12`（manifest同梱）
- 受入試験手順: [`docs/acceptance-test-v1.0.0.md`](acceptance-test-v1.0.0.md)
- リリースノート: [`docs/release-notes-v1.0.0.md`](release-notes-v1.0.0.md)
- 試験時のGUI画面・コマンド出力は実施者が保持しており、本リポジトリには添付していない。本記録のT0〜T8は実施者の報告に基づく。
