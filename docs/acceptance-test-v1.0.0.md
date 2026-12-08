# v1.0.0 実機受入試験手順

## 0. リリース順序

1. 承認済み変更をmainへ統合する。
2. mainの固定SHAから標準環境（GitHub Actions `build-rc.yml`）でRCパッケージをビルドする。
3. RCパッケージとSHA-256、ソースSHA、CI結果を提示する。
4. 責任者が open.Yellow.os 環境で本受入試験を実施する。原則は公式 open.Yellow.os 環境とし、開発版を使用する場合は製品責任者の明示承認と環境差分のリスク評価を要する。今回は 26.10 Kerria Beta2.4（開発版）で実施し、[最終RC実機受入記録](acceptance-record-v1.0.0.md)に正式受入として採用した。
5. 実機試験合格後、別途承認を得て`v1.0.0`タグを作成する。
6. exact-tag CIで正式成果物を生成・照合する。
7. 正式成果物の最終動作確認を行う。
8. 別途承認後にReleaseを公開する。

**実機試験合格前に`v1.0.0`タグを作成しない。**

## 1. 目的と範囲

open.Yellow.os Portable System Creator v1.0.0 の正式リリース候補を、open.Yellow.os 環境で受け入れるための手順を定める。受入環境は原則として公式 open.Yellow.os とし、例外は第2節に定める。対象は GUI/CLI の USB 作成、非暗号化 root、LUKS2 暗号化 root、UEFI/Legacy BIOS 起動、データ永続化、安全停止とリソース解放とする。

CLI `backup` の E2E は本試験の対象外とする（実験的機能、v1.0.0 正式サポート範囲外）。実 USB への書き込みは試験実施者が行い、本手順の作成者は実行しない。

## 2. 前提と禁止事項

- 本手順は、PR #37/#38/#39/#40 と PR #41のArchitecture amd64を含む承認済みmainの固定SHAから、標準環境（GitHub Actions `build-rc.yml`）でビルドしたRCパッケージを前提とする。PR32の文書のみを含むビルドでは、T6の`--yes`拒否やE203のroot解決不能停止は成立しない。
- 原則としてインストール済みの公式 open.Yellow.os（実ブロックデバイス上の root）から起動した実機（x86_64）を使用する。live/overlay/tmpfs 起動では root 物理ディスクを解決できず E203 で停止するため、インストール済み環境を使用する。製品責任者の明示承認と環境差分のリスク評価がある場合に限り、open.Yellow.os 開発版による受入も認める。今回は open.Yellow.os 26.10 Kerria Beta2.4（開発版、Debian 13.8ベース）で実施し、[最終RC実機受入記録](acceptance-record-v1.0.0.md)に採用した。この例外は受入環境の選択に限り、試験項目・合格条件を緩和しない。Debian 13 は開発・互換性検証環境であり、正式受入は原則 open.Yellow.os で行う。
- 試験用 USB は事前にモデル・容量・シリアルを記録し、全データ消去の承認を得る。
- 内蔵 OS ディスク、業務データ、バックアップ専用ディスクを対象にしない。
- 試験中は USB を抜かない、蓋を閉じない、電源を切らない。
- 失敗時は追加書き込みを止め、状態を保存して報告する。

## 3. 成果物と SHA-256 の確認

標準環境のRCビルド（`build-rc.yml`）のmanifestとActions artifactを使用する。ローカルtoolchainのpatchやbuild-dependency skipで作成したdebはRCとして扱わない。実機合格後にexact-tag CIで正式成果物を生成し、同じSHA照合を再実施する。

```bash
# 作業ディレクトリで、RCビルドから取得した成果物を展開
DEB="oyo-portable-system-creator_1.0.0_amd64.deb"
[[ -f "$DEB" ]] || { echo "missing $DEB"; exit 1; }
sha256sum "$DEB"
sha256sum oyo-portable-system-creator_1.0.0.dsc
sha256sum oyo-portable-system-creator_1.0.0.tar.xz
sha256sum oyo-portable-system-creator_1.0.0_amd64.changes
sha256sum oyo-portable-system-creator_1.0.0_amd64.buildinfo

# manifest の assets[].sha256 と照合する
cat manifest.json

# パッケージ同一性
dpkg-deb --field "$DEB" \
  Package Version Architecture
# 期待: Package=oyo-portable-system-creator, Version=1.0.0, Architecture=amd64
```

記録: 成果物名、SHA-256、manifest の tag/commit、照合結果、実施日時。

## 4. インストール

```bash
sudo apt install --reinstall "./$DEB"
dpkg-query -W -f='${Package} ${Version}\n' oyo-portable-system-creator
# 期待: oyo-portable-system-creator 1.0.0
```

記録: apt の要約、エラー有無、`dpkg-query` の出力。

## 5. USB デバイスの安全確認

```bash
lsblk -dn -o PATH,MODEL,SERIAL,TRAN,SIZE /dev/sdX
findmnt -rn -o SOURCE,TARGET | grep -E '/dev/sdX|/dev/mapper' || true
```

確認事項:
- 対象が `TRAN=usb` の USB であり、内蔵ディスクでない。
- 対象の全パーティションが未マウントである。
- 内蔵 OS ディスクのモデル/シリアルと一致しない。
- GUI の表示にモデル・シリアル・`[USB]` が出ている。

記録: `lsblk` 出力、USB の物理ラベル、対象 `/dev/sdX`、承認者。

## 6. 試験項目

### T0: GUI 起動と非破壊診断

```bash
oyo-portable-system-creator
```

- Polkit 認証をキャンセル: GUI が起動しないこと。
- 再実行して認証: GUI が起動すること。
- USB を選択し「診断」: 容量見積りと対象が表示され、書き込みが発生しないこと。
- 期待: 認証キャンセルで非起動、認証成功で起動、診断で `required` が表示される。
- 証跡: 画面キャプチャ、GUI ログ、`journalctl` の関連行（秘密情報を含めない）。

### T1: 非暗号化 USB の GUI 作成

- GUI で対象 USB を選択し、暗号化を無効にして「作成」。
- 最終確認で対象のモデル/シリアルを再確認して続行。
- 完了まで待つ。
- 作成後:

```bash
lsblk -o NAME,PATH,SIZE,FSTYPE,MOUNTPOINTS /dev/sdX
sudo parted -s /dev/sdX print
findmnt -rn -o SOURCE,TARGET | grep -E '/dev/sdX|/tmp/oyo-portable-' || true
sudo cryptsetup status oyoport-cryptroot 2>&1 || true
ls -d /tmp/oyo-portable-* 2>/dev/null || true
```

- 期待: GPT、BIOS Boot Partition、ESP/FAT32、/boot/ext4、root/ext4。USB のマウント、作業用マウント、暗号マッパー、作業ディレクトリが残らない。`cryptsetup status` は inactive。
- 証跡: GUI 完了画面、作成ログ、上記コマンド出力。

### T2: 非暗号化 USB の UEFI 起動と永続化

- 起動後の USB デバイス名は環境で変わる。以下の `/dev/sdX` は記録した USB の実際のパスに置き換える。
- UEFI モードで USB から起動する。
- 起動後:

```bash
[ -d /sys/firmware/efi ] && echo UEFI || echo LEGACY
findmnt -no SOURCE,FSTYPE,TARGET /
lsblk -dn -o PATH,MODEL,SERIAL,TRAN /dev/sdX
```

- 期待: UEFI、root が USB 上の ext4、USB のモデル/シリアルが記録と一致。
- 永続化:

```bash
echo "oYo v1.0.0 non-encrypted persistence $(date -Is)" > "$HOME/.oyo-v100-nonenc-test"
sync
# 再起動後
cat "$HOME/.oyo-v100-nonenc-test"
```

- 期待: 再起動後も同一内容が読める。
- 証跡: 起動モード、`findmnt`、`lsblk`、保存/再読出しの出力。

### T2b: 非暗号化 USB の Legacy BIOS 起動

- ファームウェアを Legacy BIOS（CSM）に切り替え、非暗号化 USB から起動する。
- 起動後:

```bash
[ -d /sys/firmware/efi ] && echo UEFI || echo LEGACY
findmnt -no SOURCE,FSTYPE,TARGET /
lsblk -dn -o PATH,MODEL,SERIAL,TRAN /dev/sdX
cat "$HOME/.oyo-v100-nonenc-test"
```

- 期待: Legacy BIOS、root が USB 上の ext4、USB のモデル/シリアル一致、T2 で保存したファイルが読める。
- 証跡: 上記出力、ファームウェア設定画面の写真（任意）。

### T3: LUKS2 暗号化 USB の GUI 作成

- GUI で暗号化を有効にし、パスフレーズを入力（確認用も一致させる）。
- 作成前の source preflight（すべて存在すること）:

```bash
for p in \
  usr/share/initramfs-tools/hooks/cryptroot \
  usr/share/initramfs-tools/scripts/local-top/cryptroot \
  usr/share/initramfs-tools/conf-hooks.d/cryptsetup \
  usr/sbin/cryptsetup \
  usr/sbin/update-initramfs; do
  if [ -e "/$p" ]; then stat -c '%a %n' "/$p"; else echo "MISSING $p"; fi
done
```

5ファイルのうち MISSING のものがある場合、または実行ビット（x）が必要な次の4ファイルに x がない場合は作成せず中止し、公式 open.Yellow.os の initramfs 構成を報告する。`usr/share/initramfs-tools/conf-hooks.d/cryptsetup` は設定ファイルのため 644 でよく、存在のみを確認する。

- 実行ビット必須: `usr/share/initramfs-tools/hooks/cryptroot`、`usr/share/initramfs-tools/scripts/local-top/cryptroot`、`usr/sbin/cryptsetup`、`usr/sbin/update-initramfs`
- 作成完了まで待つ。
- 作成後:

```bash
sudo blkid -o value -s TYPE /dev/sdX4   # 期待: crypto_LUKS
sudo cryptsetup luksDump /dev/sdX4 | sed -n '1,12p'  # 期待: Version: 2
sudo cryptsetup status oyoport-cryptroot 2>&1 || true # 期待: inactive
lsblk -o NAME,PATH,SIZE,FSTYPE,MOUNTPOINTS /dev/sdX
findmnt -rn -o SOURCE,TARGET | grep -E '/dev/sdX|/dev/mapper' || true
```

- 期待: LUKS2、作成後にマッパーが inactive、USB のマウントが残らない。
- 証跡: source preflight の `stat` 出力、GUI ログ、`luksDump` の Version、`cryptsetup status`、`lsblk`。

### T4: LUKS2 USB の UEFI 起動・永続化

- UEFI モードで起動し、パスフレーズを入力。
- 起動後:

```bash
findmnt -no SOURCE,FSTYPE,TARGET /   # 期待: /dev/mapper/oyoport-cryptroot ext4 /
sudo cryptsetup status oyoport-cryptroot
lsblk -dn -o PATH,MODEL,SERIAL,TRAN /dev/sdX
```

- 永続化:

```bash
echo "oYo v1.0.0 LUKS2 persistence $(date -Is)" > "$HOME/.oyo-v100-luks2-test"
sync
# 再起動後
cat "$HOME/.oyo-v100-luks2-test"
```

- 期待: LUKS2、backing device が対象 USB、rw、再起動後も同一内容。
- 証跡: 起動モード、`cryptsetup status`、`findmnt`、保存/再読出し。

### T5: LUKS2 USB の Legacy BIOS 起動とモード間データ共有

- ファームウェアを Legacy BIOS（CSM）に切り替え、USB から起動。
- 起動後:

```bash
[ -d /sys/firmware/efi ] && echo UEFI || echo LEGACY
findmnt -no SOURCE,FSTYPE,TARGET /
sudo cryptsetup status oyoport-cryptroot
lsblk -dn -o PATH,MODEL,SERIAL,TRAN /dev/sdX
cat "$HOME/.oyo-v100-luks2-test"
```

- 期待: Legacy BIOS、LUKS2 root、USB のモデル/シリアル一致、UEFI で保存したファイルが読める。
- 証跡: 上記出力、ファームウェア設定画面の写真（任意）。

### T6: CLI create（非破壊確認と作成）

```bash
# 非破壊診断
sudo oyo-portable-system-cli create --target /dev/sdX --dry-run

# --yes なしは拒否（exit 2）
sudo oyo-portable-system-cli create --target /dev/sdX; echo "exit=$?"

# --force 単独でも拒否（exit 2）
sudo oyo-portable-system-cli create --target /dev/sdX --force; echo "exit=$?"

# 明示承認して作成
sudo oyo-portable-system-cli create --target /dev/sdX --yes
```

- 期待: `--dry-run` は書き込みなし、`--yes` なし/`--force` 単独は exit 2、`--yes` で作成完了。
- 作成後は T1 と同じ解放確認を行う。
- 証跡: 各コマンドの exit code、標準出力/標準エラー、作成ログ、`lsblk`/`findmnt`。

### T7: 安全停止とリソース解放

- GUI で作成を開始し、コピー中に「キャンセル」を押す。
- 終了後:

```bash
findmnt -rn -o SOURCE,TARGET | grep -E '/dev/sdX|/tmp/oyo-portable-' || true
sudo cryptsetup status oyoport-cryptroot 2>&1 || true
ls -d /tmp/oyo-portable-* 2>/dev/null || true
```

- 期待: 対象 USB のマウント、作業用マウント、暗号マッパー、作業ディレクトリが残らない。残った場合はエラーを表示して安全停止する。
- 証跡: キャンセル画面、GUI ログ、上記出力。
- 注: SIGKILL/電源断は自動復旧の対象外。実施する場合は別途承認を得て、復旧手順を記録する。

### T8: 安全拒否（任意・非破壊）

- GUI/CLI で内蔵 OS ディスクを対象に指定し、拒否されること（E203/E201）。
- btrfs の degraded/メンバー不明環境が用意できる場合、対象 USB を列挙せず E203 で停止すること。
- 期待: 破壊的操作の前に停止し、対象ディスクが変更されない。
- 証跡: エラーメッセージ、終了コード、`lsblk` の前後比較。

## 7. 試験記録

各試験について次を記録する。

- 試験 ID、実施日時、実施者、open.Yellow.os のバージョン、カーネル、ファームウェアモード。
- 対象 USB のモデル、容量、シリアル、`/dev/sdX`。
- 使用した .deb の SHA-256 と manifest の tag/commit。
- 実行コマンド、期待結果、実結果、PASS/FAIL。
- 証跡ファイル名（スクリーンショット、ログ、コマンド出力）。
- 失敗時の状態（マウント、マッパー、作業ディレクトリ、USB の内容）。

## 8. 受入基準

- T0〜T5（T2b を含む）が PASS。
- T6 は `--dry-run`、`--yes` なし拒否、`--force` 単独拒否、`--yes` 作成が PASS。
- T7 で通常終了・キャンセル後にマウント、マッパー、作業ディレクトリが残らない。
- T8 を実施した場合、破壊的操作前に拒否される。
- 重大なデータ損失、起動不能、対象 USB の誤認、無断の残存リソースがない。

## 9. 中止条件

次のいずれかが発生したら試験を中止し、追加書き込みを行わず、状態を保存して報告する。

- 内蔵ディスクまたは意図しないデバイスへの書き込み。
- 作成後の USB が UEFI/Legacy BIOS で起動しない、または LUKS2 を解除できない。
- キャンセル/正常終了後にマウント、マッパー、作業ディレクトリが残る。
- 対象 USB のモデル/シリアルが記録と一致しない。
- パッケージの SHA-256 が manifest と一致しない。

## 10. 除外項目

- CLI `backup` の E2E（実験的、v1.0.0 正式サポート範囲外）。
- 全機種・全 USB の互換性。
- SIGKILL/電源断後の自動復旧。
- 公式 open.Yellow.os イメージ以外の配布環境。
