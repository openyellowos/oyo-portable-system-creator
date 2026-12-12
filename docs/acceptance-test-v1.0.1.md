# v1.0.1 実機受入試験手順

## 0. 目的と範囲

v1.0.1の変更影響に限定した実機受入試験を定めます。対象は、#48のAPTキャッシュ所有者修正と、修正版PSCによるUSB作成・起動が成立することの確認です。

v1.0.0の全受入試験は繰り返しません。Legacy BIOS、LUKS2暗号化root、データ永続化の全試験は今回の対象外とし、v1.0.0の[受入記録](acceptance-record-v1.0.0.md)を参照します。**v1.0.1で再試験済みとは記載しません。**

対象とする変更:

- `/etc/tmpfiles.d/oyo-portable.conf` の `partial` 行が `d /tmp/apt-archives/partial 0700 _apt root -` であること
- 新規USBの作成・UEFI起動が成立すること
- APTサンドボックスが通常動作し、未キャッシュdebの取得でsandbox警告が出ないこと

## 1. 実施順序（重要）

次の順序を守ってください。**T06とT07は、APT CLIや他のAPT操作がキャッシュディレクトリの所有者・モードを自動調整する前に実施します。**

1. RCパッケージの同一性確認（T01）
2. PSC v1.0.1のインストールとGUI起動（T02）
3. 対象候補表示と内蔵ディスク除外（T03）
4. 新規ポータブルUSBの作成（T04）
5. USBからのUEFI起動とrootファイルシステム確認（T05）
6. **起動直後、APT操作を一切行う前に**キャッシュ設定・権限を確認（T06）
7. Synapticで未キャッシュdebを新規取得（T07）
8. 再起動後の所有者・モード・アクセス維持（T08）
9. APT CLIで未キャッシュdebを取得（T09）

T06の前に `apt`、`apt-get`、Synaptic、`systemd-tmpfiles` の手動実行など、キャッシュへ触れる操作を行わないでください。T06とT07は手動 `chown`、手動 `chmod`、設定ファイル修正なしで成功することを受入条件とします。

## 2. 前提

- 実施者: TOSHIO（製品責任者）
- 対象RC: v1.0.1 RCの受入済みartifact。commit、version、architecture、`.deb` SHA-256、artifact IDはRC manifestと受入記録で特定する。
- 実施環境: 原則として公式open.Yellow.os。開発版を使う場合は製品責任者の判断でリスクを記録する。
- 実USBへの書き込みは実施者が行う。
- 証跡: 各項目のコマンド出力、画面キャプチャ、run ID、artifact ID、SHA-256を記録する。

## 3. 試験項目

### T01: RC debの同一性確認

- `dpkg-deb --field <deb> Package Version Architecture` を実行する。
- v1.0.1 RC manifestの `commit`、`version`、`architecture`、`.deb` SHA-256、artifact IDと一致することを確認する。
- `sha256sum` の値がmanifestおよび受入記録と一致すること。

合格条件: すべて一致し、manifestのcommitがRC実行の対象commitと一致する。

### T02: インストール、GUI起動、Polkit認証

- v1.0.1の `.deb` をインストールする。
- GUIを起動し、非破壊の診断操作を実行する。
- Polkit認証が専用action/helper経由で動作することを確認する。

合格条件: インストールが正常終了し、GUIが起動し、認証が成立する。権限昇格の経路が従来と変わらない。

### T03: 対象USB候補の表示、内蔵システムディスクの除外

- GUIの対象一覧にUSBストレージが表示されること。
- 内蔵システムディスクが候補に表示されないこと。

合格条件: USBのみが候補となり、内蔵ディスクが除外される。

### T04: 修正版PSCでの新規非暗号化USB作成

- v1.0.1で、非暗号化rootのUSBを新規に作成する。
- 進捗表示と完了状態を確認する。

合格条件: 作成が正常終了し、エラーで停止しない。既存USBの再利用ではなく新規作成であること。

### T05: USBからのUEFI起動、rootファイルシステム確認

- 作成したUSBからUEFIで起動する。
- `findmnt /` 等でrootファイルシステムが期待どおり（非暗号化ext4）であることを確認する。
- 起動後に手動修正を行っていないことを記録する。

合格条件: UEFI起動が成立し、rootが期待どおりである。

### T06: APTキャッシュの設定・権限確認（APT操作前）

起動直後、APT関連の操作を一切行う前に実施します。

```sh
sed -n '/apt-archives/p' /etc/tmpfiles.d/oyo-portable.conf
stat -c '%U:%G %a %n' /tmp/apt-archives /tmp/apt-archives/partial
stat -c '%U:%G %a %n' /var/lib/apt /var/lib/apt/lists /var/lib/apt/lists/partial
test -f /var/lib/apt/extended_states && echo "extended_states=present"
test -f /var/lib/apt/lists/lock && echo "lists_lock=present" || echo "lists_lock=absent"
sudo -u _apt test -w /tmp/apt-archives/partial && echo writable
sudo -u _apt test -x /tmp/apt-archives/partial && echo searchable
sudo -u nobody test -r /tmp/apt-archives/partial; echo "nobody_read=$?"
grep -R "apt-archives" /etc/apt/apt.conf.d/ 2>/dev/null
```

確認事項:

- tmpfiles設定の該当行が `d /tmp/apt-archives/partial 0700 _apt root -` である。
- 親 `/tmp/apt-archives` が `root:root 0755`。
- `partial` が `_apt:root 0700`。
- `_apt` が検索・書き込み可能。
- `/var/lib/apt` と `/var/lib/apt/lists` が `root:root 0755`。
- `/var/lib/apt/lists/partial` が `_apt:root 0700`。
- `/var/lib/apt/extended_states` が存在する。
- パッケージ一覧キャッシュ（`/var/lib/apt/lists/*_Packages` 等）はコピーされていない。`lists/lock` はAPT起動時に作成されるため、この時点では不存在でよい。
- 一般ユーザー（例: `nobody`）から読み取り・検索できない。
- APTアーカイブキャッシュが `/tmp/apt-archives` にリダイレクトされている。

合格条件: 上記すべてを、手動 `chown`・`chmod`・設定修正なしで満たす。`nobody_read` は非0（拒否）であること。

### T07: Synapticによる未キャッシュdebの新規ダウンロード

- T06の直後に実施する。
- キャッシュに存在しないdeb（例: PSC v1.0.1）をSynapticから新規に取得する。
- sandbox警告（`_apt` からアクセスできない旨の警告、`pkgAcquire::Run (13: 許可がありません)` 等）が表示されないこと。
- 新規ダウンロードが行われた証跡を取得する（ダウンロード前後のキャッシュ内容、Synapticのログ、`/tmp/apt-archives` のファイル一覧）。
- パッケージのインストールが正常終了すること。

合格条件: 警告が表示されず、未キャッシュdebが新規に取得され、インストールが正常終了する。

### T08: 再起動後の維持

- 再起動する。
- T06と同じ確認を行う。

合格条件: 再起動後も所有者・モード・`_apt` のアクセス権限が維持される。

### T09: APT CLIによる未キャッシュdebの取得

- キャッシュに存在しないdebをAPT CLIで取得する（例: `apt-get download <package>` または `apt-get install --reinstall`）。
- sandbox警告が表示されないこと。
- 取得したファイルとAPTのログを証跡として記録する。

合格条件: 警告なしで取得でき、取得物が期待どおりである。

## 4. 記録する証跡

- RCのrun ID、attempt、artifact ID、commit、version、architecture、`.deb` ファイル名・サイズ・SHA-256
- 各試験の実施日時、コマンド出力、画面キャプチャ
- T06/T07の実施順序（APT操作前にT06を実施したこと）
- 手動修正を行っていないことの記録
- 不合格・保留の場合は、その事象と取得できた証跡

## 5. 判定

- すべての合格条件を満たした場合のみ、v1.0.1 RCを実機受入済みとする。
- 1項目でも不合格・未実施の場合は受入完了とせず、PASSと記載しない。
- 回避策を適用して合格した場合は、その事実と手順を記録し、自動修正済みとは記載しない。
- 受入結果は受入記録として保存し、本手順書を結果で書き換えない。

## 6. 対象外

- Legacy BIOS起動の再試験
- LUKS2暗号化rootの再試験
- データ永続化の再試験
- CLI `backup` のE2E
- 既存ポータブル環境の自動移行
- APTサーバへの登録、正式Releaseの作成・公開

対象外の項目はv1.0.0の受入記録を参照し、v1.0.1で再試験済みとは記載しません。
