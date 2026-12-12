# oYo Portable System Creator 仕様（現行）

- 適用バージョン: v1.0.1
- 基準コミット: `53bcd531e6a299202328b099fd4161e57d03227b`
- 作成指示日: 2026-12-11
- 仕様承認: **製品責任者承認済み**（v1.0.1: 2026-12-11、#53追加: 2026-12-12）
- 文書の位置づけ: **現行の機能要求・サポート範囲の正本**。README、リリースノート、受入記録、旧設計書と矛盾する場合は本書を優先する。
- 本書は過去の試験結果を上書きしない。実施済み試験の事実は [受入記録](acceptance-record-v1.0.0.md) と [リリースノート](release-notes-v1.0.0.md) を正とする。

v1.0.1は、#48・#53の不具合修正と#47のリリースビルド環境統一、およびバージョン・関連文書の更新だけを含む。正式サポート範囲はv1.0.0から変更しない。本文中に残る「v1.0.0では」は当該バージョンでの評価・保証範囲を示す記述であり、v1.0.1で再試験したことを意味しない。実際のリリース対象commitはRC manifestと受入記録で管理し、本書へ本書自身のコミットSHAを埋め込まない。

2026-12-11のv1.0.1仕様承認（#47、#48）は保持し、2026-12-12に#53の追加を製品責任者として承認した。この仕様承認はv1.0.1の変更範囲（#47、#48、#53）に対するものであり、実機受入の完了や正式公開を承認するものではない。正式サポート範囲と、v1.0.0で受容した残存リスク（#10、#11、#28）は変更しない。

## 1. 目的と責務

open.Yellow.os の現在のシステムをUSBへコピーし、そのUSBから起動して利用できるPortable Systemを作成する。GUIとCLIは同じコア処理（Workflow/Service）を呼び、破壊操作の前に安全性を検査する。

本製品の責務は「対象USBへのPortable System作成」と「通常の安全停止・後始末」であり、ホストやUSBの全構成での動作保証ではない。

## 2. 正式サポート範囲

| 項目 | 範囲 |
| --- | --- |
| 正式サポートOS | open.Yellow.os |
| 互換性検証環境 | Debian 13（OS名だけでは実行を拒否しない） |
| コピー元root | open.Yellow.os のインストール済みroot（実機受入はbtrfs。Debian 13は検証環境） |
| 作成先root | 非暗号化ext4、または本アプリが作成するLUKS2暗号化領域上のext4 |
| 起動方式 | UEFI、Legacy BIOS（x86_64） |
| 操作 | GUIからの診断・作成、CLI `create`、通常のキャンセル・安全停止 |
| パッケージ | Debianパッケージ（amd64） |

LUKS2では作成先root領域のみを暗号化し、ESPと独立した`/boot`は非暗号化とする。

LVM/mdraid、LUKS/DM等のroot物理ディスク解決は、書込み対象からホストの物理ディスクを除外するための安全判定であり、コピー元としての正式サポートではない。コピー元の正式サポートはopen.Yellow.osのインストール済みrootとする。

## 3. GUI・CLI機能仕様

### GUI

- 対象USBの一覧に path、vendor/model、serial、TRAN を表示する
- 非破壊診断を実行できる
- 作成前に容量・構成・権限・マウント/暗号化状態を検査する
- 進捗を表示し、協調的キャンセルを受け付ける
- 特権処理は専用Polkit actionと固定インストール先のhelperを経由する

### CLI

- `oyo-portable-system-cli create --target <device> [--source <path>] [--dry-run] [--yes]`
- `oyo-portable-system-cli backup ...` は実験的機能（第7節）
- `--dry-run` は `--yes` なしで非破壊実行できる
- `--dry-run` 以外の `create`/`backup` は `--yes` を必須とし、未指定は exit 2 で拒否する
- `--force` は非推奨の互換オプションであり、安全検査や `--yes` 要件を迂回しない
- 主な終了コード: E121（root権限）、E122（コマンド/暗号化前提不足）、E123（キャンセル）、E124（実行排他）、E125（残存リソース検出）、E203（システムディスク/解決不能）

## 4. USBのパーティション構成

GPT上に次の4パーティションを作成する。

1. BIOS Boot Partition（Legacy BIOS用GRUB）
2. EFI System Partition（FAT32）
3. `/boot`（ext4、非暗号化）
4. root（ext4、またはLUKS2暗号化領域上のext4）

初期設計の2パーティション記述は履歴であり、現行仕様ではない。

## 5. 安全要件

- 書込み候補はUSB transportのみ。RM/HOTPLUG単独や不明TRANは候補にしない
- btrfs subvolume、LUKS2/DM、LVM、NVMe、mmcblk、USB root、複数基底デバイスを解決し、rootが存在する物理ディスクは除外する。解決不能時はE203で停止する
- precheckで取得した `major/minor/diskseq` を破壊処理境界で照合し、ディスクID変更を検出する
- 残存マウント・swap・crypt・作業ディレクトリを検出し、不明時は書き込み前にE125で停止する。不明なマウントは自動解除しない
- GUI/CLI共通の実行排他（E124）
- LUKS2作成前に、コピー元rootのcryptsetup/initramfs統合を検査し、不足時はE122で停止する
- 作成中はsystemd-logindのsleep/idle inhibitorを取得し、後始末後に解放する
- 対象USBの全データを消去する。作成前にバックアップが必要で、作成途中のUSBを元へ戻すロールバック機能はない
- 内蔵OSディスク、業務データ、バックアップ専用ディスクを対象にしない

## 6. キャンセル・異常終了・クリーンアップ

- 正常終了・通常のエラー・協調的キャンセルでは、`finally` で後始末（マウント解除、暗号マッパーclose、作業ディレクトリ削除、inhibitor解放）を試みる。対象USB上のswapは作成時に有効化しない（残存swapはprecheckで検出しE125で停止する）
- マウント解放などの安全確認に失敗した場合は、作業ディレクトリを保持し、成功として扱わずエラーとして報告する。再実行時はE125で安全停止する
- 正常終了時の作業ディレクトリ削除は `shutil.rmtree(..., ignore_errors=True)` のため、削除失敗は報告されずディレクトリが残存し得る。マウントを伴わないディレクトリの残存だけでE125になるとは限らない（E125は残存マウント等の検出時）
- キャンセルはE123で通知する
- SIGKILL、突然の電源断、管理対象プロセス群を脱出した子孫による残存は自動復旧を保証しない。再実行前に管理者が状態を確認する
- 残存リソースを検出した場合はE125で安全停止する

## 7. 正式サポート範囲外

- CLI `backup`（実験的機能。安全性の基準は緩和しない。E2E未実施）
- 一般Debian/Ubuntuの正式サポート
- 復元・修復
- LVM/mdraidのコピー元対応、本アプリが作成するLUKS2以外のdm-crypt構成の移行・復旧
- 作成先rootにext4以外のファイルシステムを使用する構成（コピー元rootのbtrfsは対象外ではない）
- 差分バックアップ、ネットワーク経由バックアップ
- firstboot固有の初期化処理の正常性保証（第8節）

## 8. firstbootの位置づけ

firstbootは作成時に配置され、初回起動時に一度だけ実行される設計だが、v1.0.0では以下を区別する。

| 項目 | 状態 |
| --- | --- |
| 配置処理（script/unit/enable、`/var/lib/oyo-portable/firstboot.done`による単回実行設計） | 実装済み（Workflow 92%） |
| 個別テスト | なし（WorkflowテストではDummyに置換） |
| firstbootの実機動作確認（単回実行・SSH host key再生成を含む） | 未確認 |
| 一度だけ実行されることの実機確認 | 未確認 |

実装内容は `systemd-machine-id-setup` の実行（コピー元に有効なmachine-idがある場合は置換されない）、SSH host keyの削除、`dpkg-reconfigure openssh-server` の実行（失敗は `|| true` で許容）、完了フラグ作成、service無効化である。`dpkg-reconfigure` の失敗が許容されるため、**SSH host keyの再生成成功は保証しない**。`dpkg-reconfigure` が失敗しても完了フラグは作成されるが、それより前のコマンドが失敗した場合は `set -e` により終了し、フラグは作成されない。USB向け最適化（journald volatile、tmpfs、cacheリダイレクト等）は作成時に `OptimizeService`（Workflow 85%）が適用し、firstbootでは行わない。

USB向け最適化は `OptimizeService` が担当する。**v1.0.0では、firstboot固有の初期化処理（machine-id、SSH host key、単回実行等）の正常性を個別に保証しない。** USBの起動成功をfirstboot機能の試験PASSとは扱わない。追加実装・追加試験はv1.0.0では要求しない。

### v1.0.1でのUSB向け最適化の扱い

- APTアーカイブキャッシュの `partial` を `_apt:root 0700` で作成するよう修正した（#48）。親の `/tmp/apt-archives` は `root:root 0755`、リダイレクト先は従来どおり `/tmp/apt-archives` とする。APTサンドボックスは無効化せず、権限も広げない。
- ポータブルUSB作成時、`/var/lib/apt` 配下の管理情報（`extended_states`、`mirrors` 等）を保持し、再取得可能なパッケージ一覧キャッシュ `/var/lib/apt/lists/*` だけを除外する（#53）。作成先に `/var/lib/apt/lists` を `root:root 0755`、`/var/lib/apt/lists/partial` を `_apt:root 0700` で用意し、systemd-tmpfilesでも起動時に再適用する。パッケージ一覧はSynapticまたは`apt update`で再取得する。
- これらの修正は新規に作成するポータブル環境に適用される。既存のポータブル環境へPSCを更新インストールしても、その環境内の `/etc/tmpfiles.d/oyo-portable.conf` は自動修正されない。既存環境は手動で修正する必要がある（手順は[リリースノート](release-notes-v1.0.1.md)を参照）。
- 既存環境を自動で移行する機能は提供しない。

## 9. 既知の制限・未検証事項

- 公開済みopen.Yellow.os ISOでのE2Eは未実施。受入は26.10 Kerria Beta2.4（開発版）で実施
- 公開ISO固有の環境差分が製品動作に与える影響は未検証
- btrfs degraded環境の実機試験は未実施
- CLI `backup` のE2Eは未実施（正式範囲外）
- 電源断・SIGKILLからの復旧は保証外
- CLIで作成したUSBの起動試験は未実施
- X11のみの別環境、inactive/remoteセッションのPolkit動作は未検証
- T8は内蔵ディスク拒否試験のみ
- CLI拒否試験の非破壊性はLUKS UUID・パーティション構成の一致で確認。全セクタ比較は未実施
- Python破損時・Pythonランタイム更新時のmaintainer script実動作は未検証（v1.0.0の正式debで受容）
- コピー元のmachine-idが有効な場合、firstboot後も同一IDが残る可能性がある（`systemd-machine-id-setup`は既存の有効IDを置換しない）
- SSH host keyの再生成は、`dpkg-reconfigure openssh-server` の失敗が許容されるため保証されない

## 10. 旧v1完了条件からの変更決定

旧設計書 `doc/oyo-portable-system-creator.md` のv1完了条件と、現行仕様の差異を記録する。

| 項目 | 旧v1設計 | 現行 v1.0.0 | 決定 |
| --- | --- | --- | --- |
| CLI create | 完了条件。CLIで同等処理が完走 | 正式サポート。T6 PASS | 継続 |
| CLI backup | v1機能（実験的扱いへ更新済み） | 実験的・正式サポート範囲外。E2E未実施 | 範囲外へ変更 |
| firstboot | USB向け最適化をfirstbootで適用 | 最適化は作成時（OptimizeService）。firstbootはmachine-id setupとSSH host key削除・再設定（成功保証なし）。個別テスト・実機確認なし | 実装と保証範囲を変更。v1.0.0では保証しない |
| E120 | 使用しない（OS名で拒否しない） | エラー体系にE120なし | 継続 |
| 公式oYo ISO E2E | 明記なし | 公開ISO未検証。タグ前必須とせず、リスク受容。正式ISO作成時にスモークテスト | 未検証事項として受容 |
| パーティション構成 | 初期設計は2パーティション | 4パーティション（BIOS Boot + ESP + /boot + root） | 現行構成を採用 |
| 受入環境 | open.Yellow.os | Kerria Beta2.4（開発版）で受入。公開ISOは未検証 | 開発版受入を正式採用（リスク受容） |
| LUKS preflight（#35） | 生成済みinitramfs内容の検査を含む | ソース側5ファイルの静的検査を実装。内容検査は未実施 | v1.0.0の必須条件から除外（[2026-12-09 製品責任者承認](https://github.com/openyellowos/oyo-portable-system-creator/issues/35#issuecomment-7551240924)） |

### #35 受入条件3の例外承認

- 生成済みinitramfsの内容検査は未実施
- ソース側の必要ファイルの存在・実行ビット検査は実装済み
- 正常例・不足例・noexec例の非破壊テストはPASS。実行ビット確認時の `path.stat()` `OSError` はE122として扱う実装だが、専用テストはない。それ以前の `path.is_file()` がFalseを返す場合は「missing」として扱われる（`is_file()`自体の例外送出をmissingと断定するものではない）。あらゆる読み取り失敗がE122になるわけではない
- LUKS2作成、UEFI/Legacy起動、パスフレーズ復号、データ永続化の実機試験はPASS
- v1.0.0では生成済みinitramfs内容検査を必須受入条件から除外（製品責任者承認 2026-12-09）
- 未実施として記録し、PASSとは扱わない

※ Issue #35 の経過コメントには「読み取り失敗例の非破壊テストはPASS」と記載があったが、現行テストに専用テストは確認できない。本書では未実施として扱う。訂正コメント: https://github.com/openyellowos/oyo-portable-system-creator/issues/35#issuecomment-7553028128

## 11. 受容済み残存リスク

以下は2026-12-06に製品責任者が[受容](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7455665897)した。受容は問題の解消・修正完了を意味しない。

- #10 サスペンド: logind経由の通常サスペンド/アイドルは抑止。蓋閉じ、強制スリープ、管理者による上書き、電源断、ファームウェア動作は保証外（P2）
- #11 異常終了: 通常エラーと協調的キャンセルでは後始末。SIGKILL・電源断・管理外子孫による残存は自動復旧を保証しない（P2）
- #28 Wayland/Polkit: Polkit境界は専用action/helperで限定。Qt/D-Bus/XDG警告の根本原因は未解消、X11のみ・inactive/remoteは未検証（P3）

## 12. 文書の役割と変更管理

| 文書 | 役割 |
| --- | --- |
| `docs/specification.md`（本書） | 現行製品仕様の正本 |
| `README.md` | 利用方法・製品概要 |
| `docs/release-notes-v1.0.0.md` | 版ごとの変更内容・リリース時点の記録 |
| `docs/acceptance-record-v1.0.0.md` | 実施済み試験の証跡 |
| `docs/release-notes-v1.0.1.md` | v1.0.1の変更内容・検証範囲 |
| `docs/acceptance-test-v1.0.1.md` | v1.0.1の実機受入試験手順 |
| `doc/oyo-portable-system-creator.md` | v1開発時の実装タスク分解書（履歴資料） |

- 旧設計書の記載を現行の要求として扱わない
- 過去の試験証跡は、現行仕様の変更によって書き換えない
- 仕様変更時は本書を更新し、適用バージョン・基準コミット・承認日を更新する
- リリースノートと受入記録は、それぞれの時点の記録として保持する

変更履歴:

- 2026-12-11: v1.0.1リリース準備として適用バージョン・基準コミットを更新し、#48のAPTキャッシュ所有者修正と既存環境の扱いを追記した。正式サポート範囲の実質変更はない。
