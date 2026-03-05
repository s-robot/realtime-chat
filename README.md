# OpenAI Realtime API Voice-to-Voice 対話システム

OpenAI Realtime APIを使用した音声対話システムです。マイクで話しかけると、AIがリアルタイムで音声で応答します。

## セットアップ

### 1. 仮想環境の有効化

```bash
source venv/bin/activate
```

### 2. 環境変数の確認

`OPENAI_API_KEY` が設定されていることを確認してください。

```bash
echo $OPENAI_API_KEY
```

## 使用方法

```bash
python voice_chat.py
```

- マイクに向かって話しかけてください
- AIがリアルタイムで音声で応答します
- 終了するには `Ctrl+C` を押してください

## 機能

- リアルタイム音声認識（Whisper）
- 音声での応答生成
- サーバーサイドVAD（発話検出）
- 日本語対応

## 技術仕様

- サンプリングレート: 24000Hz
- チャンネル: モノラル
- フォーマット: PCM 16bit
- モデル: gpt-4o-realtime-preview
