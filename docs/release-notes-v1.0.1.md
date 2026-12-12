# v1.0.1 リリースノート

## 位置付け

v1.0.1は、v1.0.0およびv1.0.1の実機受入で見つかった不具合2件の修正と、RC・正式リリースのビルド環境を統一するリリース基盤の整備だけを含む保守リリースです。新機能の追加、正式サポート範囲の拡張、その他の残存Issueへの対応は行いません。

本稿はv1.0.1の変更内容と検証範囲を記録するものです。**本稿の更新時点（#53修正後のRC再ビルド前）では、実機受入試験と正式タグビルドは未実施です。** 実施済みでない試験をPASSとして記載しません。実施結果は受入記録に追記し、本稿を遡って書き換えません。

## v1.0.0からの変更

### 1. APTキャッシュディレクトリの所有者不備を修正（#48）

v1.0.0で作成したポータブル環境では、`/tmp/apt-archives/partial` が `root:root 0700` で作成されていました。APTのサンドボックスユーザー `_apt` がこのディレクトリへ入れないため、Synaptic等のダウンロードがroot権限にフォールバックし、警告が表示されていました。

v1.0.1では、systemd-tmpfiles設定の該当行を次のとおり変更します。

```text
d /tmp/apt-archives/partial 0700 _apt root -
```

- 親の `/tmp/apt-archives` は従来どおり `root:root 0755`。
- APTアーカイブキャッシュのリダイレクト先は従来どおり `/tmp/apt-archives`。
- APTサンドボックスは無効化せず、権限を広げない。
- 他のUSB向け最適化設定（journald volatile、tmpfs等）は変更しない。

### 2. RCと正式リリースのビルド環境を統一（#47）

v1.0.0では、RCを `ubuntu-24.04`、正式タグビルドを `ubuntu-latest`（当時Ubuntu 26.04）で実行したため、`dh-python` のバージョン差で `.deb` のSHA-256が実機試験済みRCと一致しませんでした。

v1.0.1のリリース基盤は次を実装します。

- RCと正式タグビルドを共通の `workflow_call` 実装に集約し、runnerを `ubuntu-24.04` に固定。バージョンは `debian/changelog` から取得する。
- runnerイメージ、ビルド依存パッケージ、ツールチェーンの実バージョンをmanifestに記録し、正規化したfingerprintで照合する。
- タグ作成前に同一commitを独立に2回ビルドし、環境fingerprint、`.deb`、ソース成果物の一致を確認する。
- 正式タグビルド後に、受入済みRCとタグビルドのcommit・version・architecture・環境・成果物を照合し、不一致・取得不能・検証不能時は公開をHOLDする。
- 比較判定と最終判定を分離し、必須処理の失敗・skip・証跡欠落時は比較がPASSでも最終判定をHOLDとする。
- タグとGitHub Releaseの作成・公開は自動化しない。管理者の確認と製品責任者の承認を経た手動操作とする。

`ubuntu-24.04` ラベルとAPTリポジトリは可変であり、完全な再現可能ビルドを保証するものではありません。実環境の差分を検出してHOLDする方式です。

### 3. APT管理ディレクトリと状態情報を保持（#53）

v1.0.1の実機受入T07で、新規作成したポータブルUSBの `/var/lib/apt` が完全に空になり、Synapticが `lists/lock` を開けずに起動できない不具合を確認しました。

原因は、USB作成（createモード）のrsync除外設定が `/var/lib/apt/*` を一括除外していたことです。このため `/var/lib/apt/extended_states` などの管理情報と `/var/lib/apt/lists`・`lists/partial` が作成先に存在しませんでした。

v1.0.1では次に修正します。

- createモードの一括除外 `/var/lib/apt/*` を削除し、`/var/lib/apt` 配下の管理情報をコピーする。
- 再取得可能なパッケージ一覧キャッシュ `/var/lib/apt/lists/*` は従来どおりコピーしない。
- 作成先に `/var/lib/apt/lists` を `root:root 0755`、`/var/lib/apt/lists/partial` を `_apt:root 0700` で作成し、systemd-tmpfiles設定でも起動時に再適用する。
- パッケージ一覧はSynapticの再読込または `apt update` で取得する。コピーは行わない。
- APTサンドボックス（`_apt`）は無効化せず、権限も広げない。

### 4. バージョンと文書

- `debian/changelog` を 1.0.1（Debian native、revisionなし、distribution `unstable`）に更新。
- `docs/specification.md` の適用バージョンと基準コミットを更新。
- 本リリースノートと、v1.0.1向け実機受入試験手順を追加。

## サポート範囲

正式サポート範囲はv1.0.0から変更しません。

- 正式サポートOS: open.Yellow.os（Debian 13は開発・互換性検証環境）
- 作成先root: 非暗号化ext4、または本アプリが作成するLUKS2暗号化領域上のext4
- 起動方式: UEFI、Legacy BIOS（x86_64）
- パッケージ: Debianパッケージ（amd64）

v1.0.0の受入記録が対象とした構成・範囲を引き継ぎます。v1.0.1でLegacy BIOSおよびLUKS2暗号化の全試験を再実施するものではなく、再試験済みとも記載しません。

## 既存ポータブル環境への影響

本修正は**新規に作成するポータブル環境**に適用されます。既存のポータブル環境へPSCを更新インストールしても、その環境内の `/etc/tmpfiles.d/oyo-portable.conf` は自動修正されません。自動移行機能は提供しません。

既存環境では、修正前の設定が残っている間、Synaptic等で同じ警告が発生する可能性があります。

## 既存環境の安全な手動修正手順

対象は、PSCで作成済みのポータブル環境をそのUSBから起動した状態です。ホスト環境の設定を変更する手順ではありません。

1. Synaptic、APT、その他のパッケージ操作を終了する。
2. 対象ファイルを確認し、バックアップを取る。

   ```sh
   sudo sed -n '/apt-archives/p' /etc/tmpfiles.d/oyo-portable.conf
   sudo cp -a /etc/tmpfiles.d/oyo-portable.conf /etc/tmpfiles.d/oyo-portable.conf.bak
   ```

3. 該当行を `d /tmp/apt-archives/partial 0700 _apt root -` に修正する。行が無い場合は追加しない（v1.0.0由来の環境には存在する）。
4. 設定を適用する。

   ```sh
   sudo systemd-tmpfiles --create /etc/tmpfiles.d/oyo-portable.conf
   ```

5. 所有者・モード・アクセスを確認する。

   ```sh
   stat -c '%U:%G %a %n' /tmp/apt-archives /tmp/apt-archives/partial
   sudo -u _apt test -w /tmp/apt-archives/partial && echo writable
   sudo -u _apt test -x /tmp/apt-archives/partial && echo searchable
   ```

   親が `root:root 755`、partialが `_apt:root 700`、`_apt` が書き込み・検索可能であることを確認します。一般ユーザーからアクセスできないことも確認してください。

6. 再起動し、同じ所有者・モード・アクセスが維持されることを確認する。

設定ファイルを修正せずに `chown` だけを行っても、再起動後のtmpfiles適用で元に戻ります。適用コマンドの前に、対象環境のファイル内容を必ず確認してください。

### #53（`/var/lib/apt` が空）の手動修正

本修正前のPSCで作成したポータブル環境では、`/var/lib/apt` が空になっている可能性があります。対象環境をUSBから起動し、APT操作を行う前に次を実行してください。

```sh
sudo mkdir -p /var/lib/apt/lists/partial
sudo chown root:root /var/lib/apt/lists
sudo chmod 755 /var/lib/apt/lists
sudo chown _apt:root /var/lib/apt/lists/partial
sudo chmod 700 /var/lib/apt/lists/partial
sudo apt update
```

確認:

```sh
stat -c '%U:%G %a %n' /var/lib/apt /var/lib/apt/lists /var/lib/apt/lists/partial
```

`/var/lib/apt` と `lists` が `root:root 755`、`lists/partial` が `_apt:root 700` であれば、Synapticを起動できます。`extended_states` は失われた自動/手動インストール区分を復元できないため、必要に応じて `apt-mark` で状態を確認してください。この手順は既存環境の応急復旧であり、PSCによる自動移行ではありません。

## 既知の制限

- v1.0.0の既知の制限を引き継ぎます。firstboot固有の初期化（machine-id、SSH host key、単回実行）の正常性は個別に保証しません。
- USBの起動成功をfirstboot機能の試験PASSとは扱いません。
- Legacy BIOS、LUKS2暗号化、データ永続化の実機試験はv1.0.1では再実施しません。v1.0.0の受入記録を参照してください。
- `ubuntu-24.04` ラベルとAPTリポジトリは可変です。環境fingerprintは差分検出であり、完全な再現可能ビルドの保証ではありません。
- GitHub Actions artifactの保持は90日です。期限前に管理されたリリース記録へ退避する必要があります。
- 公開前のlive tag照合とRuleset確認は手動運用です。GitHubに原子的な「このタグのときだけ公開」操作はありません。

## 残存Issue

- #47: リリース基盤の実装・コードレビュー・自動テストは完了。実際のRC二重ビルド、正式タグビルド、cross-run artifact取得、環境・成果物照合はv1.0.1のリリース工程で検証する。完了までOpenを維持する。
- #48: コード修正・自動テストは完了。実機受入（新規USB作成、未キャッシュdebのSynaptic/APT CLI取得、再起動後の維持）が完了するまでOpenを維持する。
- #53: コード修正・自動テストは完了。修正後のRCによる実機受入（新規USB作成、APT管理ディレクトリ、Synaptic初回起動）が完了するまでOpenを維持する。
- その他の残存Issue（#10、#11、#28等）はv1.0.1の対象外であり、状態を変更しない。

## 検証済み事項と未検証事項

本稿の作成時点で検証済みなのは、コード修正、回帰テスト、独立レビュー、main CIまでです。

未検証（PASSとして扱わない）:

- 実機受入試験（T01〜T09）
- v1.0.1 RCの実ビルドと二重ビルド比較
- 正式タグビルドと受入RCの照合
- cross-run artifactの取得・保持・期限の実挙動
- 実環境での環境fingerprint一致
- 管理者による公開前live ref照合とRuleset確認
- 正式GitHub Releaseの作成・公開

実施結果は受入記録に記録し、本稿の未検証項目を実施済みとして書き換えません。
