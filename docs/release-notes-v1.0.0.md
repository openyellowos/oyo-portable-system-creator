# v1.0.0 リリースノート

## 位置付け

open.Yellow.os Portable System Creator の最初の正式安定版です。目的は、対象USBにPortable Systemを作成し、そのUSBから起動して利用できることです。**正式サポート対象には非暗号化・LUKS2暗号化root、UEFI・Legacy BIOS起動を含めます。** ただし、実機検証の対象バージョンと範囲は下記で区別します。

この文書はv1.0.0の**検証範囲を記録したもの**です。本文中の検証結果は明記した実機構成とコミットに限定します。Gitタグ・GitHub Releaseの作成や公開を意味しません。

2026-12-08、承認済みmain `1b7d9b3cb704a520927a2ecdc30d9bc0b9ac8b12` から標準環境でビルドした最終RCを open.Yellow.os 26.10 Kerria Beta2.4（開発版）で実機受入し、製品責任者が正式受入として採用しました。詳細は[最終RC実機受入記録](acceptance-record-v1.0.0.md)に記録しています。

## v0.6.2からの主な改善

- GUI/CLI起動経路、USB選択・事前診断・コピー進捗表示を改善。
- GUIの協調的キャンセル・閉じる操作と、外部コマンド群の管理を改善。
- CLI/GUI共通の実行排他（E124）を導入。
- 作業用マウント、対象USBのマウント・swap・cryptなどの残存リソースを検出し、不明な状態では破壊的な書き込み前に安全停止（E125）。不明なマウントは自動解除しない。
- USB書き込み対象をUSB transportに限定し、btrfsマルチデバイスを含むルート物理ディスクを候補から除外。degraded btrfsやroot物理ディスクを解決できない場合（overlay/tmpfs、LVM/暗号化の解決失敗等）はE203で安全停止。
- CLIの`create`/`backup`に`--yes`を必須化。`--force`は非推奨で、デバイス・マウント・暗号化の安全検査を迂回しない。
- LUKS2作成前にコピー元のcryptsetup/initramfs統合を検査し、不足時はE122で停止。
- 処理中と後始末を含む期間にsystemd-logindのsleep/idle inhibitorを取得・解放。
- GUIの権限昇格を専用Polkit actionと固定インストール先のhelperに限定。
- Debianパッケージの依存関係・検証、タグに固定したリリース候補CIとSHA-256照合を整備。GitHub Releaseの公開は自動化しない。

## v1.0.0の正式サポート対象

本文書の受入結果は、PR #37〜#44 を統合した承認済みmain `1b7d9b3cb704a520927a2ecdc30d9bc0b9ac8b12` を前提とします。

- **正式サポートOSはopen.Yellow.os**。Debian 13は開発・互換性検証環境として扱い、OS名だけを理由に実行を拒否しません。実行可否は必須コマンド、構成、権限、マウント/暗号化状態、容量、安全性の検査で判断します。
- **非暗号化root（ext4）およびアプリが作成するLUKS2暗号化root**。LUKS2の場合は暗号化領域を開いた後にrootをext4として利用し、ESPと独立した`/boot`は暗号化の対象外です。
- **UEFIおよびLegacy BIOS起動（x86_64）**。GPT上にBIOS Boot PartitionとEFI System Partitionを用意し、GRUBの`i386-pc`と`x86_64-efi`の両起動方式に対応します。
- GUIからのUSB診断・作成と通常の安全停止/クリーンアップ。ホストやUSBの全構成での動作保証とは異なります。
- CLI `backup` は実験的機能であり、v1.0.0の正式サポート範囲外です。安全性の基準は緩和しません。

製品責任者による2026-12-03の追加入力では、**公開済み`v0.6.2`でLUKSおよびLegacy BIOS起動に成功した実績がある**とのことです。さらに2026-12-05、Draft PR #32の検証時コミット `14e2fcbc0132ab8070e623dd85075b69f59fc55a` から作成したローカル`1.0.0` Debianパッケージを用い、**LUKS2暗号化USBの作成・UEFI/Legacy BIOS両方式での実起動・両起動方式を跨いだ保存データの可読性**を確認しました。これらは同一テストUSB・PC上の実機証跡であり、未作成の`v1.0.0` Gitタグからの公式成果物テストではありません。

## 実機確認済みの動作

**非暗号化USBの検証**: PR #30統合後main `6e069a01f831846d06ccfb7ac0d48effb98aa80b` 由来の`oyo-portable-system-creator_0.6.2_all.deb`（SHA-256 `b37499e27c81d2094fe4ee348e3f429e432db4e7727458039c39bcb80bed9a43`）を利用しました。

**LUKS2 USBの検証**: Draft PR #32の検証時コミット `14e2fcbc0132ab8070e623dd85075b69f59fc55a` からローカルでビルドした`oyo-portable-system-creator_1.0.0_all.deb`（SHA-256 `9da7227f979576b56efb736eab8ea832db6c8a627b574e5d5f620e0d8db78f66`）を導入し、作成・UEFI/Legacy BIOS起動・永続性を確認しました。**どちらのdebもv1.0.0正式タグの成果物ではありません。** 公開前にexact-tag CIで生成した成果物を別途照合します。

| 検証項目 | 結果 | 範囲 |
| --- | --- | --- |
| Debianパッケージのビルド・導入 | PASS | 0.6.2（PR #30統合後）とローカル1.0.0候補deb（SHA-256再確認、0.6.2→1.0.0更新） / Debian 13.8、x86_64 |
| 専用Polkit認証とGUI起動 | PASS | 0.6.2（PR #30統合後）と1.0.0候補deb / Wayland上のX11/XWayland互換経路 |
| USB検出と非破壊診断 | PASS | 0.6.2と1.0.0候補deb / Transcend TS128GESD310C, 119.2 GiB |
| 非暗号化Portable USBのGUI作成 | PASS | PR #30統合後0.6.2ビルド / GPT、BIOS Boot Partition、ESP/FAT32、/boot/ext4、root/ext4 |
| 作成正常終了後のマウント・作業用一時ディレクトリ解放 | PASS | 今回のUSB作成正常系 |
| 非暗号化USBからのUEFI起動 | PASS | PR #30統合後0.6.2ビルド / 同一テストPC、root=/dev/sdb4 (ext4, rw) |
| 非暗号化USBでの再起動後のデータ保持 | PASS | PR #30統合後0.6.2ビルド / 同一USB・PC |
| LUKS2 USB作成・暗号化マッパー解放 | PASS | 1.0.0候補deb、`/dev/sdb4`にLUKS Version 2、作成後マッパーinactive |
| LUKS2 + UEFI起動 | PASS | 暗号化マッパー上のext4がroot。`cryptsetup status`でLUKS2と元USBを確認 |
| LUKS2 rootの再起動後データ保持 | PASS | テスト文字列を保存し再起動後に同一内容を読取 |
| LUKS2 + Legacy BIOS起動 | PASS | BIOSモード、暗号化rootで起動。USBフルシリアル同定済み |
| UEFIで保存したファイルのLegacy BIOS起動後の読取 | PASS | 同じUSB（TS128GESD310C、serial `51291284I91669860005`）で一致を確認 |

上表は2026-12-05までの検証記録です（特記なき行は Debian 13.8 x86_64）。最終RCに対する受入結果は次節に記載します。

[非暗号化USB作成・起動記録](https://github.com/openyellowos/oyo-portable-system-creator/issues/11#issuecomment-7278927127) / [UEFIとrootの確認](https://github.com/openyellowos/oyo-portable-system-creator/issues/11#issuecomment-7278975720) / [非暗号化データ永続性確認](https://github.com/openyellowos/oyo-portable-system-creator/issues/11#issuecomment-7279065366) / [Polkit実機検証](https://github.com/openyellowos/oyo-portable-system-creator/issues/29#issuecomment-7278248909) / [1.0.0候補版のLUKS2作成](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7437965828) / [LUKS2 UEFI実起動](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7438031405) / [LUKS2データ永続化](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7438075259) / [Legacy BIOS起動](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7438186921) / [物理USB同定と起動方式間データ共有](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7438223035)。

## 最終RCの実機受入（2026-12-08）

承認済みmain `1b7d9b3cb704a520927a2ecdc30d9bc0b9ac8b12` から標準環境（`build-rc.yml`）でビルドしたRCパッケージを、open.Yellow.os 26.10 Kerria Beta2.4（開発版、Debian 13.8ベース、kernel `6.12.118+deb13-amd64`、amd64）で実機受入しました。製品責任者が正式受入として採用し、公開ISO固有の環境差分は残存リスクとして受容しています。

- RC commit: `1b7d9b3cb704a520927a2ecdc30d9bc0b9ac8b12`
- `.deb` SHA-256: `f59d45399a5ddff910a85f529a5d220470b651d3a7348636afc096ef8d71f23e`
- RC archive SHA-256: `a917dc5575c767327a5df423c05a5b699f7476fbf89cee2764fd5d6efec19458`
- テスト: 241 tests OK（skipなし）
- 詳細: [最終RC実機受入記録](acceptance-record-v1.0.0.md)

| ID | 試験項目 | 結果 |
| --- | --- | --- |
| — | RCアーカイブ・deb・manifest照合 / インストール | PASS |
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

公開ISO固有の環境差分による製品動作への影響は未検証です。

## 安全上の注意と既知の制限

- **対象USBの全データが消去されます。** 作成前にバックアップし、内蔵OSディスクと取り違えないよう、モデル・容量・デバイス名を確認してください。作成途中の不完全なUSBを元の状態へロールバックする機能ではありません。
- 通常のlogind経由のサスペンド/アイドル抑止を実装していますが、蓋閉じ、強制スリープ、管理者による抑止上書き、電源断やファームウェアの動作までは保証しません。USB作成中は蓋を閉じたり電源を切ったりしないでください（[#10](https://github.com/openyellowos/oyo-portable-system-creator/issues/10)）。
- 通常のエラーと協調的キャンセルでは後始末を試みます。SIGKILL、突然の電源断、管理対象プロセス群を脱出した子孫による残存マウント・不完全な出力は自動復旧を保証しません。異常終了後に再実行する場合は管理者による状態確認が必要です。残存リソースを検出した場合は安全停止します（[#11](https://github.com/openyellowos/oyo-portable-system-creator/issues/11)）。
- root GUIはX11/XWayland互換経路を利用します。D-Bus、XDG_RUNTIME_DIR、Qtスタイル関連の警告が観測されることがありますが、今回の実機シナリオでは主要機能の障害は確認されませんでした。すべての表示環境やテーマ追従を保証するものではありません（[#28](https://github.com/openyellowos/oyo-portable-system-creator/issues/28)）。
- **最終RCでの実機確認範囲**: 非暗号化USBのUEFI/Legacy BIOS起動、LUKS2暗号化USBのUEFI/Legacy BIOS起動、再起動・起動方式変更後のデータ保持、CLI createの拒否・作成、キャンセル時のリソース解放を確認済み。一方、btrfs degraded環境、CLI backupのE2E、電源断/SIGKILL時の復旧、CLIで作成したUSBの起動試験、X11のみの別環境、inactive/remoteセッションのPolkit動作、公開済みopen.Yellow.os ISO全体でのエンドツーエンド試験は未実施です。T8は内蔵ディスク拒否試験のみのPASSです。CLI拒否試験の非破壊性はLUKS UUID・パーティション構成の一致で確認し、ディスク全セクタの比較は実施していません。公開ISOとの環境差分が製品動作に与える影響は未検証であり、影響が環境差分に限定できるとは断定しません。全機種互換・強制電源断時の復旧を保証するものではありません。
- btrfsの全メンバーやmissing属性を安全に特定できない場合（degraded構成、sysfs情報の欠落等）、またはrootの物理ディスクを解決できない場合（overlay/tmpfs、LVM/暗号化の解決失敗等）は、対象USBを列挙せずE203で停止します。

## リリース時の必須ゲート（記録）

[リリース追跡Issue #31](https://github.com/openyellowos/oyo-portable-system-creator/issues/31)に従い、次を満たすまでタグ作成・公開を行わないでください。

タグ作成前に、承認済みmainの固定SHAから標準環境（`build-rc.yml`）でRCパッケージをビルドし、責任者によるopen.Yellow.os実機受入を完了してください。本記録の受入は open.Yellow.os 26.10 Kerria Beta2.4（開発版）で実施したものであり、公開済みISOでの全実機試験はタグ作成前の必須条件としません（製品責任者承認済み）。以下はその後のゲート記録です。

1. **最終RCの実機受入は2026-12-08にPASS。** 承認済みmain `1b7d9b3...` から標準環境でビルドしたRC（`.deb` SHA-256 `f59d4539...f23e`）を Kerria Beta2.4 でT0〜T8実施し、製品責任者が[正式受入として採用](acceptance-record-v1.0.0.md)。公開ISO固有の環境差分は残存リスクとして受容し、公開済みISOでの全実機試験はタグ作成前の必須条件としない。今後Kerria正式版ISO作成時にPSCスモークテストを実施する。LUKS2とLegacy BIOSの現行候補版回帰実機確認は2026-12-05にもPASS。#10・#11・#28の残存リスクは2026-12-06に製品責任者が[Issue #31で正式に受容](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7455665897)。この受容は各Issueの修正完了・クローズ、独立レビュー免除、タグ・Release公開許可ではありません。
2. `v1.0.0`と`debian/changelog`の版、Debian distribution、公開用ノートを独立レビューし、mainへ承認済みの変更だけを統合する。
3. GitHubのActive Tag Ruleset `protect-release-tags`（ID: 28660228）が`refs/tags/v*`を対象とし、更新・削除禁止、除外なし、**管理者画面でBypass listが空**であることを確認する。
4. 新規`v1.0.0`タグは別途明示承認後に、承認済みmainの正確なコミットにのみ作成する。既存の`v0.6.2`タグ/Releaseは変更しない。
5. exact-tag Actionsでテスト、Debianソース・バイナリビルド、manifestとハッシュ照合が成功し、管理者が公開直前にタグSHA・Ruleset・成果物を再照合する。
6. GitHub Releaseは自動作成・公開されない。管理者による明示的な最終承認と手動公開を別途必要とする。
