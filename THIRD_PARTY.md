# 利用部品と配布範囲

- 自作のライブラリ・CLI・試験: MIT（LICENSE）。
- 外部の実行時Pythonパッケージ: xlrd 2.0.2（BSD、旧 .xls の読み取り専用）の1つ。下の「許可」を参照。CSV、ZIP、XML、CLI、JSON Schemaの限定語彙検証にはPython標準ライブラリを利用。試験は Python 標準ライブラリで動く。xlrd は実行時の依存で、試験の .xls の確認でも使う。公式の検査器との照合だけ、試験専用の任意依存である jsonschema を使い、入っていなければその確認は skip になる。wheel をビルドする確認は setuptools が使える環境でだけ行い、無ければ skip になる。Schema・検証器・見本も自作部分（MIT）。PyQt6・PySide6は使用しない。
- Python実行環境: PSF License等のPythonに付属するライセンスが適用される。Python本体はこのリポジトリに同梱しない。
- setuptools: Pythonパッケージのビルドに指定するMITのツール。実行時依存ではない。

Python、Expat、zlib等を別のアプリに同梱する場合は、それぞれのライセンスと表示義務が適用される。このリポジトリの実装・試験は、同梱物全体のライセンスの監査や、署名・公証・販売配布の受入を証明するものではない。

## 固定した版

- xlrd 2.0.2（BSD、実行時の依存、旧 .xls の読み取り専用）。`xlrd==2.0.2` を pyproject.toml の `dependencies` と uv.lock で固定している。
- jsonschema 4.26.0（MIT、試験だけの依存、配布物に入らない）。`jsonschema==4.26.0` を pyproject.toml の `optional-dependencies.test` と uv.lock で固定している。

jsonschema が連れてくる試験用の部品（すべて試験だけ、配布物に入れない）と版・ライセンス: attrs 26.1.0（MIT）・jsonschema-specifications 2025.9.1（MIT）・referencing 0.37.0（MIT）・rpds-py 2026.9.1（MIT）・typing-extensions 4.16.0（PSF、Python 3.11 のみ）。版は uv.lock で固定している。

試験用の仮想環境: Python 3.11・3.14 に上記の固定した版を使用します。試験環境自体は配布物に含めません。

## xlrd の許可文全文（配布物に同梱）

xlrd 2.0.2 の dist-info/LICENSE の原文を、旧部分の許可文・謝辞も含めて転載する。製品 wheel の dist-info に本ファイルを同梱する。

```text
There are two licenses associated with xlrd. This one relates to the bulk of
the work done on the library::

    Portions copyright © 2005-2009, Stephen John Machin, Lingfo Pty Ltd
    All rights reserved.

    Redistribution and use in source and binary forms, with or without
    modification, are permitted provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice,
    this list of conditions and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright notice,
    this list of conditions and the following disclaimer in the documentation
    and/or other materials provided with the distribution.

    3. None of the names of Stephen John Machin, Lingfo Pty Ltd and any
    contributors may be used to endorse or promote products derived from this
    software without specific prior written permission.

    THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
    AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO,
    THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
    PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS
    BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
    CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
    SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
    INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
    CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
    ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF
    THE POSSIBILITY OF SUCH DAMAGE.

This one covers some earlier work::

    /*-
     * Copyright (c) 2001 David Giffin.
     * All rights reserved.
     *
     * Based on the the Java version: Andrew Khan Copyright (c) 2000.
     *
     *
     * Redistribution and use in source and binary forms, with or without
     * modification, are permitted provided that the following conditions
     * are met:
     *
     * 1. Redistributions of source code must retain the above copyright
     *    notice, this list of conditions and the following disclaimer.
     *
     * 2. Redistributions in binary form must reproduce the above copyright
     *    notice, this list of conditions and the following disclaimer in
     *    the documentation and/or other materials provided with the
     *    distribution.
     *
     * 3. All advertising materials mentioning features or use of this
     *    software must display the following acknowledgment:
     *    "This product includes software developed by
     *     David Giffin <david@giffin.org>."
     *
     * 4. Redistributions of any form whatsoever must retain the following
     *    acknowledgment:
     *    "This product includes software developed by
     *     David Giffin <david@giffin.org>."
     *
     * THIS SOFTWARE IS PROVIDED BY DAVID GIFFIN ``AS IS'' AND ANY
     * EXPRESSED OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
     * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
     * PURPOSE ARE DISCLAIMED.  IN NO EVENT SHALL DAVID GIFFIN OR
     * ITS CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
     * SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT
     * NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
     * LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
     * HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT,
     * STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
     * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED
     * OF THE POSSIBILITY OF SUCH DAMAGE.
     */
```
