#!/usr/bin/env python3
"""
OpenAI Realtime API を使った Voice-to-Voice 対話システム
"""

import asyncio
import base64
import json
import os
import sys
import pyaudio
import websockets
from typing import Optional

# オーディオ設定
SAMPLE_RATE = 24000
CHANNELS = 1
CHUNK_SIZE = 1024
FORMAT = pyaudio.paInt16

# OpenAI Realtime API 設定
OPENAI_API_KEY = os.environ.get("OPENAI_KEY")
REALTIME_API_URL = "wss://api.openai.com/v1/realtime?model=gpt-realtime"


class VoiceChat:
    def __init__(self):
        self.audio = pyaudio.PyAudio()
        self.input_stream: Optional[pyaudio.Stream] = None
        self.output_stream: Optional[pyaudio.Stream] = None
        self.websocket: Optional[websockets.WebSocketClientProtocol] = None
        self.is_running = False
        self.audio_buffer = bytearray()
        self.is_playing = False  # AI発話中フラグ

    def setup_audio(self):
        """オーディオストリームを初期化"""
        self.input_stream = self.audio.open(
            format=FORMAT,
            channels=CHANNELS,
            rate=SAMPLE_RATE,
            input=True,
            frames_per_buffer=CHUNK_SIZE
        )

        self.output_stream = self.audio.open(
            format=FORMAT,
            channels=CHANNELS,
            rate=SAMPLE_RATE,
            output=True,
            frames_per_buffer=CHUNK_SIZE
        )

    def cleanup_audio(self):
        """オーディオリソースをクリーンアップ"""
        if self.input_stream:
            self.input_stream.stop_stream()
            self.input_stream.close()
        if self.output_stream:
            self.output_stream.stop_stream()
            self.output_stream.close()
        self.audio.terminate()

    async def connect(self):
        """WebSocket接続を確立"""
        headers = {
            "Authorization": f"Bearer {OPENAI_API_KEY}",
            "OpenAI-Beta": "realtime=v1"
        }

        self.websocket = await websockets.connect(
            REALTIME_API_URL,
            additional_headers=headers
        )

        # セッション設定を送信
        session_config = {
            "type": "session.update",
            "session": {
                "modalities": ["text", "audio"],
                "instructions": "あなたは親切で有能なアシスタントです。日本語で会話してください。簡潔に回答してください。",
                "voice": "alloy",
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "input_audio_transcription": {
                    "model": "whisper-1",
                    "language": "ja",

                },
                "turn_detection": {
                    "type": "server_vad",
                    "threshold": 0.5,
                    "prefix_padding_ms": 300,
                    "silence_duration_ms": 500
                }
            }
        }

        await self.websocket.send(json.dumps(session_config))
        print("セッション設定を送信しました")

    async def send_audio(self):
        """マイクからの音声をWebSocketに送信"""
        while self.is_running:
            try:
                if self.input_stream and self.input_stream.is_active():
                    audio_data = self.input_stream.read(CHUNK_SIZE, exception_on_overflow=False)
                    audio_base64 = base64.b64encode(audio_data).decode('utf-8')

                    message = {
                        "type": "input_audio_buffer.append",
                        "audio": audio_base64
                    }

                    if self.websocket:
                        await self.websocket.send(json.dumps(message))

                await asyncio.sleep(0.01)
            except Exception as e:
                if self.is_running:
                    print(f"音声送信エラー: {e}")

    async def receive_messages(self):
        """WebSocketからメッセージを受信して処理"""
        while self.is_running:
            try:
                if self.websocket:
                    message = await self.websocket.recv()
                    data = json.loads(message)
                    await self.handle_message(data)
            except websockets.exceptions.ConnectionClosed:
                print("接続が閉じられました")
                self.is_running = False
            except Exception as e:
                if self.is_running:
                    print(f"受信エラー: {e}")

    async def handle_message(self, data: dict):
        """受信したメッセージを処理"""
        event_type = data.get("type", "")

        # デバッグ: 全イベントをログ出力
        if event_type == "response.audio.delta":
            pass  # 音声データは大量に来るのでスキップ
        else:
            print(f"[DEBUG] イベント: {event_type}")

        if event_type == "session.created":
            print("セッションが作成されました")

        elif event_type == "session.updated":
            print("セッションが更新されました")

        elif event_type == "input_audio_buffer.speech_started":
            print("\n[あなたが話し始めました...]")

        elif event_type == "input_audio_buffer.speech_stopped":
            print("[あなたが話し終わりました]")

        elif event_type == "input_audio_buffer.committed":
            print("[DEBUG] 音声バッファがコミットされました")

        elif event_type == "conversation.item.created":
            print("[DEBUG] 会話アイテムが作成されました")

        elif event_type == "conversation.item.input_audio_transcription.completed":
            transcript = data.get("transcript", "")
            if transcript:
                print(f"あなた: {transcript}")

        elif event_type == "response.created":
            print("[DEBUG] レスポンス生成開始")
            print(f"[DEBUG] response.created詳細: {json.dumps(data, indent=2, ensure_ascii=False)}")

        elif event_type == "response.output_item.added":
            print("[DEBUG] 出力アイテム追加")

        elif event_type == "response.content_part.added":
            print("[DEBUG] コンテンツパート追加")

        elif event_type == "response.audio_transcript.delta":
            delta = data.get("delta", "")
            print(delta, end="", flush=True)

        elif event_type == "response.audio_transcript.done":
            print()  # 改行

        elif event_type == "response.audio.delta":
            # 音声データを再生
            if not self.is_playing:
                print("[DEBUG] 音声再生開始")
            self.is_playing = True
            audio_base64 = data.get("delta", "")
            if audio_base64:
                audio_data = base64.b64decode(audio_base64)
                if self.output_stream:
                    self.output_stream.write(audio_data)

        elif event_type == "response.audio.done":
            self.is_playing = False
            print("[DEBUG] 音声出力完了")

        elif event_type == "output_audio_buffer.stopped":
            # インタラプト発生
            self.is_playing = False
            print("[DEBUG] インタラプト検出 - AI発話を停止")

        elif event_type == "response.done":
            self.is_playing = False
            print("[DEBUG] レスポンス完了")
            response = data.get("response", {})
            status = response.get("status")
            status_details = response.get("status_details")
            print(f"[DEBUG] status: {status}, status_details: {status_details}")

        elif event_type == "error":
            error = data.get("error", {})
            print(f"エラー: {error.get('message', '不明なエラー')}")
            print(f"[DEBUG] エラー詳細: {json.dumps(error, indent=2, ensure_ascii=False)}")

    async def run(self):
        """メインループを実行"""
        if not OPENAI_API_KEY:
            print("エラー: OPENAI_API_KEY 環境変数が設定されていません")
            sys.exit(1)

        print("=" * 50)
        print("Voice-to-Voice 対話システム")
        print("=" * 50)
        print("マイクに向かって話しかけてください。")
        print("終了するには Ctrl+C を押してください。")
        print("=" * 50)

        try:
            self.setup_audio()
            await self.connect()

            self.is_running = True

            # 送信と受信を並行して実行
            await asyncio.gather(
                self.send_audio(),
                self.receive_messages()
            )

        except KeyboardInterrupt:
            print("\n\n終了します...")
        except Exception as e:
            print(f"エラーが発生しました: {e}")
        finally:
            self.is_running = False
            if self.websocket:
                await self.websocket.close()
            self.cleanup_audio()
            print("クリーンアップ完了")


def main():
    voice_chat = VoiceChat()
    asyncio.run(voice_chat.run())


if __name__ == "__main__":
    main()
