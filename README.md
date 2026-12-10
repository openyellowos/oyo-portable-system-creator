# oyo-portable-system-creator

**v1.0.0の検証範囲と既知の制限:** [リリースノート](docs/release-notes-v1.0.0.md)、[最終RC実機受入記録](docs/acceptance-record-v1.0.0.md)。#10・#11・#28の残存リスクは[責任者受容済み](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7455665897)です。

open.Yellow.os 用の portable USB 作成ツールです（v1）。正式サポートは open.Yellow.os、Debian 13 は開発・互換性検証環境です。

現行仕様の正本: [docs/specification.md](docs/specification.md)。

## 使い方（インストール済みパッケージ）

GUI:

```bash
oyo-portable-system-creator
```

CLI:

```bash
sudo oyo-portable-system-cli create --target /dev/sdX --dry-run
sudo oyo-portable-system-cli create --target /dev/sdX --yes
```

`backup` は実験的機能であり、v1.0.0の正式サポート範囲外です。使用する場合は対象と影響を理解したうえで実行してください。

```bash
# 実験的機能（正式サポート範囲外）
sudo oyo-portable-system-cli backup --source /mnt/src-root --target /dev/sdY --yes
```

非dry-runの`create`/`backup`では、`--yes` は対象USBの全データ消去を明示的に承認する必須オプションです。`--force` は旧コマンドとの互換用で非推奨であり、`--yes` の代替にはならず、デバイス・マウント・暗号化などの安全検査も迂回しません。

## 開発者向け（ソースcheckoutから実行）

以下は開発・検証用です。インストール済みパッケージの利用者向けコマンドは上記を使用してください。

```bash
sudo python3 -m src.main create --target /dev/sdX --yes
src/bin/oyo-portable-system-creator
```

## 対応範囲
- open.Yellow.os（正式サポート）
- Debian 13は開発・互換性検証環境（OS名だけでは実行を拒否しない）
- USB上のext4 root（非暗号化、または本アプリが作成するLUKS2暗号化root）
- GPT + BIOS Boot Partition + EFI/FAT32 + /boot/ext4 + root/ext4
- x86_64でのUEFI起動、Legacy BIOS起動（非暗号化root・LUKS2 rootとも最終RCで実機確認済み）

正式サポート対象OSはopen.Yellow.osです。Debian 13は開発・互換性検証環境として扱い、OS名だけを理由に実行を拒否しません。実行可否は必須コマンド、対象構成、権限、マウント/暗号化状態、容量、安全性の検査で判断します。

LUKS2ではroot領域を暗号化します。ESPと独立した`/boot`は非暗号化です。2026-12-05に、v1.0.0候補パッケージで作成したLUKS2 USBからのUEFI/Legacy BIOS起動とデータ保持を実機確認しました（[実機証跡](https://github.com/openyellowos/oyo-portable-system-creator/issues/31#issuecomment-7438223035)）。これは特定PC・USBでの確認であり、正式なタグ成果物の検証やすべての機種での動作保証ではありません。

## 後始末と制限

通常のエラーやGUIの協調的キャンセル・通常の閉じる操作では、取得・マウントしたリソースを追跡し、対象のマウントと暗号 mapper を解放して後始末を試みます。対象USB上のswapは作成時に有効化しません（残存swapは事前検査で検出し安全停止します）。一方、SIGKILL、突然の電源断、管理対象プロセス群から脱出した子孫などによる異常終了後の自動復旧・完全な後始末は保証できません。再実行前には残存リソースを管理者が確認してください。

btrfsの全メンバーやmissing属性を安全に特定できない場合（degraded構成、sysfs情報の欠落等）、またはrootの物理ディスクを解決できない場合（overlay/tmpfs、LVM/暗号化の解決失敗等）は、対象USBを列挙せずE203で停止します。

## USB 作成中のサスペンド抑止

USB 作成処理では systemd-logind の `sleep` / `idle` inhibitor を取得し、処理とマウント解除などの後始末が終わった後に解放します。これは logind を経由する通常のサスペンド要求と logind 自身の自動アイドル処理を抑止するためのもので、画面ロックやディスプレイ消灯を一律に無効化するものではありません。logind の `IdleAction=lock` は idle inhibitor の影響を受ける場合があります。

蓋スイッチは別の logind 設定・低レベル inhibitor・デスクトップ環境の電源管理に依存します。このアプリは `handle-lid-switch` inhibitor を取得しないため、蓋を閉じた際のサスペンドを保証して防ぐことはできません。管理者による inhibitor の上書き、logind を迂回するサスペンド、ファームウェアやハードウェアによる電源断・スリープも抑止対象外です。

## 非対応
- 一般 Debian/Ubuntu
- 復元/修復
- LVM・mdraid、および本アプリが作成するLUKS2以外の任意のdm-crypt構成の移行・復旧
- CLI `backup` の実機E2E（実験的機能。v1.0.0の正式サポート範囲外。[Issue #36](https://github.com/openyellowos/oyo-portable-system-creator/issues/36)）

## テスト

```bash
python3 -m src.main create --help
python3 -m src.main backup --help
python3 -m unittest discover -s tests -v
python3 -m compileall src
```

正式リリース前の実機受入試験は[v1.0.0 実機受入試験手順](docs/acceptance-test-v1.0.0.md)を参照してください。

## Debian パッケージ作成

パッケージは Debian source format `3.0 (native)` を使用します。`debian/control` の `Build-Depends` は `debhelper-compat (= 13)`、`dh-python`、`python3` です（`debhelper` パッケージが `debhelper-compat (= 13)` を提供します）。これらに加えてビルドツールの `build-essential` と `dpkg-dev` を用意します。

```bash
sudo apt install build-essential dpkg-dev debhelper dh-python python3
```

以下は `Build-Depends` ではなく、ローカルで CI のテストやリリース補助作業も行う場合に追加するツールです。`python3-pyqt6` と `rsync` は CI のテスト環境用、`devscripts` は `dch` コマンド用です。

```bash
sudo apt install devscripts python3-pyqt6 rsync
```

ソースパッケージとバイナリパッケージは、それぞれ次のコマンドでビルドできます（生成物は親ディレクトリに出力されます）。

実行時コマンドとDebian 13の提供パッケージ、Depends / Recommends / Essentialによる導入保証、およびホストと対象イメージの違いは[Debian 13ランタイム依存関係一覧](docs/debian-runtime-dependencies.md)を参照してください。

GUIの特権起動は、インストール済みパッケージの固定パスhelperと専用Polkit actionを使用します。ソースcheckoutからのGUI起動は開発用として現在のユーザー権限で実行され、checkout内のコードをPolkit経由でroot実行しません。checkoutで特権動作を試す場合は、Debianパッケージを隔離環境へ構築して確認してください。設計と実機再テスト手順は[Polkit権限境界](docs/polkit-privilege-boundary.md)を参照してください。

```bash
# バイナリパッケージ（.deb）
dpkg-buildpackage -us -uc -b

# ソースパッケージ（.dsc と native source tarball）
dpkg-buildpackage -us -uc -S

# CI と同様にソースとバイナリをまとめてビルド
dpkg-buildpackage -us -uc
```

生成物を確認します。`.changes` と `.buildinfo` には成果物の一覧と SHA-256 が記録されます。ソースパッケージの展開確認では `.dsc` と tarball の整合性も検査できます。

```bash
PACKAGE_VERSION=REPLACE_WITH_BUILT_VERSION  # 説明用の置き換え値。実際にビルドしたバージョンを指定する
ls -l ../oyo-portable-system-creator_${PACKAGE_VERSION}_*
dpkg-deb --info ../oyo-portable-system-creator_${PACKAGE_VERSION}_*.deb
dpkg-deb --contents ../oyo-portable-system-creator_${PACKAGE_VERSION}_*.deb
sed -n '1,240p' ../oyo-portable-system-creator_${PACKAGE_VERSION}_*.changes
sed -n '1,240p' ../oyo-portable-system-creator_${PACKAGE_VERSION}_*.buildinfo
ls -l ../oyo-portable-system-creator_${PACKAGE_VERSION}.dsc ../oyo-portable-system-creator_${PACKAGE_VERSION}.tar.*
dpkg-source -x ../oyo-portable-system-creator_${PACKAGE_VERSION}.dsc /tmp/oyo-portable-system-creator-source-${PACKAGE_VERSION}
```

## リリース手順

リリースは「RCの独立2ビルドと比較」→「実機受入」→「製品責任者の明示承認」→「annotated tag の作成」→「正式タグビルドと受入RCの照合」の順に進めます。`.github/workflows/build-release.yml` は annotated tag の push で起動し、受入済みRCとの照合に成功した場合のみ `verified-release-candidate-*` を作成します。GitHub Release の作成・公開は行わず、Release への添付も行いません。手順・metadata形式・HOLD条件・保持期間・公開前確認は[リリースワークフロー](docs/release-workflow.md)に集約しています。

`debian/changelog` の先頭エントリを、リリース時に決定したバージョンに更新し、ディストリビューションを `unstable` などのリリース済み値にします（`UNRELEASED` のままではワークフローの検証に失敗します）。Git タグは changelog のバージョンと一致させ、`vMAJOR.MINOR.PATCH` 形式にします。`3.0 (native)` 形式なので Debian revision は付けません。タグは `v<決定したバージョン>`、changelog は `debian revision` を付けない同じバージョン、という対応です。

`debian/changelog` は手動編集もできますが、`devscripts` に含まれる `dch` を使って更新できます。`dch -i` は現在のバージョンを機械的に増分する操作であり、プロジェクトの次のリリース版を決めるものではありません。リリース版は別途決定し、指定する場合は native version（Debian revision なし）を渡します。以下の値は書式を示すだけのプレースホルダーで、実際のリリース版を示していません。

```bash
RELEASE_VERSION=REPLACE_WITH_DECIDED_VERSION  # プレースホルダー。実際に決定したバージョンに置き換える
dch --newversion "$RELEASE_VERSION"
```

生成されたエントリの内容とディストリビューション（`unstable` など）を編集し、バージョンがタグ名から `v` を除いた値と一致することを確認します。ここまでがバージョン決定と changelog 更新であり、まだタグは作成しません。Ruleset によりタグの更新・削除は禁止されているため、タグ作成のコマンドはこの README には記載しません。[リリースワークフロー](docs/release-workflow.md)の受入・承認手順に従い、RCの二重ビルド比較・実機受入・製品責任者の明示承認を経た場合にのみ annotated tag を作成してください。

ワークフローは `.deb`、`.dsc`、`.changes`、`.buildinfo`、native source tarball を検査し、`.changes` と `.dsc` に記録されたファイル一覧・サイズ・SHA-256 も照合します。Actions artifact の保持期間は90日であり、期限前に管理者が管理されたリリース記録へ退避し、artifact ID・run/attempt・保存先・SHA-256 を記録します。GitHub Release への公開は別作業であり、管理者が workflow summary・最終判定・verified artifact を確認してから行います。
