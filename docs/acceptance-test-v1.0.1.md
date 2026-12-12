# v1.0.1 実機受入試験手順

## 0. 目的と範囲

v1.0.1の変更影響に限定した実機受入試験を定めます。対象は、#48のAPTキャッシュ所有者修正、#53のAPT管理ディレクトリ・状態情報の保持、修正版PSCによるUSB作成・起動が成立することの確認です。

v1.0.0の全受入試験は繰り返しません。Legacy BIOS、LUKS2暗号化root、データ永続化の全試験は今回の対象外とし、v1.0.0の[受入記録](acceptance-record-v1.0.0.md)を参照します。**v1.0.1で再試験済みとは記載しません。**

対象とする変更:

- `/etc/tmpfiles.d/oyo-portable.conf` の `partial` 行が `d /tmp/apt-archives/partial 0700 _apt root -` であること
- 新規USBの `/var/lib/apt` に管理情報が保持され、`lists` と `lists/partial` が適切な所有者・モードで存在すること
- 新規USBの作成・UEFI起動が成立すること
- APTサンドボックスが通常動作し、未キャッシュdebの取得でsandbox警告が出ないこと

## 1. 実施順序（重要）

次の順序を守ってください。**T06とT07は、APT CLIや他のAPT操作がキャッシュディレクトリの所有者・モードを自動調整する前に実施します。**

1. RCパッケージの同一性確認（T01）
2. PSC v1.0.1のインストールとGUI起動（T02）
3. 対象候補表示と内蔵ディスク除外（T03）
4. 母艦のAPT管理情報を記録（T04前）
5. 新規ポータブルUSBの作成（T04）
6. USBからのUEFI起動とrootファイルシステム確認（T05）
7. **起動直後、APT操作を一切行う前に**キャッシュ設定・権限とAPT管理情報を確認（T06）
8. Synapticで初回起動・一覧再取得・未キャッシュdeb取得（T07）
9. 再起動後の所有者・モード・アクセス維持（T08）
10. APT CLIで未キャッシュdebを取得（T09）

T06の前に `apt`、`apt-get`、Synaptic、`systemd-tmpfiles` の手動実行など、キャッシュへ触れる操作を行わないでください。T06とT07は手動 `chown`、手動 `chmod`、設定ファイル修正なしで成功することを受入条件とします。

## 2. 前提

- 実施者: TOSHIO（製品責任者）
- 対象RC: v1.0.1 RCの受入済みartifact。commit、version、architecture、`.deb` SHA-256、artifact IDはRC manifestと受入記録で特定する。
- 実施環境: 原則として公式open.Yellow.os。開発版を使う場合は製品責任者の判断でリスクを記録する。
- 実USBへの書き込みは実施者が行う。
- 証跡: 各項目のコマンド出力、画面キャプチャ、run ID、artifact ID、SHA-256を記録する。T04前の母艦 `/var/lib/apt/extended_states` の存在・内容・SHA-256も記録する。
- 管理情報保持を実証するため、原則として `/var/lib/apt/extended_states` が存在する母艦で実施する。存在しない場合は「存在しない」ことと理由を記録し、保持試験は未実施（未検証）として扱う。存在しないこと自体を不具合とはしない。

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

### T04前: 母艦のAPT管理情報の記録

USB作成前に、母艦のAPT管理情報を記録します。これはT06で保持を照合するための基準です。

```sh
stat -c '%U:%G %a %n' /var/lib/apt/extended_states
sha256sum /var/lib/apt/extended_states
sudo cat /var/lib/apt/extended_states | head -20
```

記録事項:

- `/var/lib/apt/extended_states` の存在/不存在
- 所有者・モード
- SHA-256と内容の先頭部分

存在しない場合は、その事実と理由を記録します。存在しないこと自体を不具合とはせず、T06の保持照合は未実施（未検証）として扱います。今回の実機受入では、可能な限り `extended_states` が存在する母艦で管理情報保持を実証してください。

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
sha256sum /var/lib/apt/extended_states
sudo -u _apt test -r /var/lib/apt/lists/partial && echo apt_readable
sudo -u _apt test -w /var/lib/apt/lists/partial && echo apt_writable
sudo -u _apt test -x /var/lib/apt/lists/partial && echo apt_searchable
sudo -u nobody test -r /var/lib/apt/lists/partial; echo "nobody_lists_read=$?"
find /var/lib/apt/lists -maxdepth 1 -type f -printf '%f\n'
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
- `_apt` が `/var/lib/apt/lists/partial` を読み書き・検索できる。
- 一般ユーザー（例: `nobody`）は `/var/lib/apt/lists/partial` を読めない。
- T04前の記録で `extended_states` が存在した場合、T06でも存在し、内容またはSHA-256が母艦の記録と一致する。
- パッケージ一覧キャッシュ（`/var/lib/apt/lists/*_Packages` 等）はコピーされていない。`lists/lock` はAPT起動時に作成されるため、この時点では不存在でよい。
- APTアーカイブキャッシュが `/tmp/apt-archives` にリダイレクトされている。

合格条件: 上記すべてを、手動 `chown`・`chmod`・設定修正なしで満たす。`nobody_read` は非0（拒否）であること。`extended_states` が母艦に存在した場合は、保持が確認できること。

### T07: Synapticによる未キャッシュdebの新規ダウンロード

- T06の直後に、次の順序で実施する。手動 `mkdir`・`chown`・`chmod`・`apt update` による事前修正は行わない。
1. Synapticを初回起動する。
2. ロックファイル関連のエラー（`lists/lock` を開けない、list ディレクトリをロックできない等）が出ないことを確認する。
3. Synapticの「再読込」を実行する。
4. パッケージ一覧が新規に取得されることを確認する（進捗、`/var/lib/apt/lists` の更新、Synapticのログ）。
5. sandbox警告（`_apt` からアクセスできない旨の警告、`pkgAcquire::Run (13: 許可がありません)` 等）が表示されないことを確認する。
6. キャッシュに存在しないdebとして `tree` を選択し、ダウンロード・インストールする。PSC v1.0.1はAPTサーバに未登録のため主試験対象にしない。
7. インストールが正常終了し、`/tmp/apt-archives` と `/var/lib/apt/lists/partial` の所有者・モードが維持されていることを確認する。
- ダウンロード前後のキャッシュ内容、Synapticのログ、`/tmp/apt-archives` のファイル一覧を証跡として取得する。

合格条件: 初回起動でロックエラーが出ず、再読込で一覧が取得され、sandbox警告なしで未キャッシュdebを取得・インストールでき、権限が維持される。

### T08: 再起動後の維持

- 再起動する。
- `/var/lib/apt`、`/var/lib/apt/lists`、`/var/lib/apt/lists/partial` の所有者・モードを確認する。
- `_apt` の読み書き・検索権限と、一般ユーザーからのアクセス拒否を確認する。
- #48の `/tmp/apt-archives` と `partial` の所有者・モード、`_apt` のアクセス権限を確認する。
- `extended_states` の存在を確認する。T07のパッケージ操作で内容が変化し得るため、T06時点との無条件のSHA-256一致は要求しない。
- T07で取得したパッケージ一覧は永続ext4上に残るのが正常であるため、一覧キャッシュが空であることを合格条件にしない。

合格条件: 再起動後もディレクトリ・所有者・モード・`_apt` のアクセス権限が維持され、ロックエラーなくSynapticを起動できる。

### T09: APT CLIによる未キャッシュdebの取得

- キャッシュに存在しない `tree` を用意し、今回のAPTアーカイブキャッシュを実際に使用する。

```sh
ls -l /tmp/apt-archives/*tree* 2>/dev/null || echo "tree cache absent"
sudo apt-get --download-only install --reinstall tree
ls -l /tmp/apt-archives/*tree*
```

- 実行前にキャッシュが存在しないこと、実行後に新規取得されることを確認する。
- sandbox警告が表示されないこと。
- 取得したファイルとAPTのログを証跡として記録する。
- `apt-get download` は今回の主試験手順に使用しない。

合格条件: 警告なしで未キャッシュdebが新規取得され、取得物が期待どおりである。

## 4. 記録する証跡

- RCのrun ID、attempt、artifact ID、commit、version、architecture、`.deb` ファイル名・サイズ・SHA-256
- 各試験の実施日時、コマンド出力、画面キャプチャ
- T06/T07の実施順序（APT操作前にT06を実施したこと）
- T04前の母艦 `extended_states` の存在・内容・SHA-256と、T06での照合結果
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
