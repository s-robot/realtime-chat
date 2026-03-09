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
from queue import Queue, Empty
import threading

# オーディオ設定
SAMPLE_RATE = 24000
CHANNELS = 1
CHUNK_SIZE = 1024
FORMAT = pyaudio.paInt16

# OpenAI Realtime API 設定
OPENAI_API_KEY = os.environ.get("OPENAI_KEY")
REALTIME_API_URL = "wss://api.openai.com/v1/realtime?model=gpt-realtime"


class AudioHandler:
    def __init__(self):
        self.p = pyaudio.PyAudio()
        self.stream_in: Optional[pyaudio.Stream] = None
        self.stream_out: Optional[pyaudio.Stream] = None
        self.audio_queue: Queue = Queue()
        self.is_running = False
        self.playback_thread: Optional[threading.Thread] = None

    def start_streams(self):
        self.stream_in = self.p.open(
            format=FORMAT,
            channels=CHANNELS,
            rate=SAMPLE_RATE,
            input=True,
            frames_per_buffer=CHUNK_SIZE
        )
        self.stream_out = self.p.open(
            format=FORMAT,
            channels=CHANNELS,
            rate=SAMPLE_RATE,
            output=True,
            frames_per_buffer=CHUNK_SIZE
        )

        # 再生用スレッドを開始
        self.is_running = True
        self.playback_thread = threading.Thread(target=self._playback_loop, daemon=True)
        self.playback_thread.start()

        print("マイクとスピーカーを接続しました")

    def _playback_loop(self):
        """別スレッドで音声を再生"""
        while self.is_running:
            try:
                # 短いタイムアウトでキューから取得
                data = self.audio_queue.get(timeout=0.01)
                if self.stream_out and self.stream_out.is_active():
                    self.stream_out.write(data)
            except Empty:
                pass
            except Exception as e:
                if self.is_running:
                    print(f"[ERROR] 再生エラー: {e}")

    def read_audio(self):
        if self.stream_in and self.stream_in.is_active():
            return self.stream_in.read(CHUNK_SIZE, exception_on_overflow=False)
        return None

    def queue_audio(self, data):
        """音声データをキューに追加"""
        self.audio_queue.put(data)

    def clear_audio_queue(self):
        """キューをクリアして即座に再生を停止"""
        cleared = 0
        while not self.audio_queue.empty():
            try:
                self.audio_queue.get_nowait()
                cleared += 1
            except Empty:
                break
        if cleared > 0:
            print(f"[INFO] {cleared}個の音声チャンクをクリア")

    def is_audio_playing(self):
        """キューにデータがあるか確認"""
        return not self.audio_queue.empty()

    def close(self):
        self.is_running = False
        if self.playback_thread:
            self.playback_thread.join(timeout=1.0)
        if self.stream_in:
            self.stream_in.stop_stream()
            self.stream_in.close()
        if self.stream_out:
            self.stream_out.stop_stream()
            self.stream_out.close()
        self.p.terminate()


async def audio_sender(ws, audio: AudioHandler):
    """マイク入力を送信するタスク"""
    print("[INFO] 音声送信を開始...")
    try:
        while True:
            data = await asyncio.to_thread(audio.read_audio)
            if data:
                base64_audio = base64.b64encode(data).decode("utf-8")
                event = {
                    "type": "input_audio_buffer.append",
                    "audio": base64_audio
                }
                await ws.send(json.dumps(event))
            await asyncio.sleep(0.001)
    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[ERROR] 送信エラー: {e}")


async def event_handler(ws, audio: AudioHandler):
    """AIからの応答を受信・再生するタスク"""
    print("[INFO] 応答待機中...")
    is_playing = False

    try:
        async for message in ws:
            event = json.loads(message)
            event_type = event.get("type")

            if event_type == "session.created":
                print("[INFO] セッション作成完了")

            elif event_type == "session.updated":
                print("[INFO] セッション設定完了")

            elif event_type == "input_audio_buffer.speech_started":
                # キューにデータがあれば再生中とみなす
                actually_playing = is_playing or audio.is_audio_playing()
                print(f"\n[USER] 発話開始 (is_playing={is_playing}, queue_has_data={audio.is_audio_playing()})")
                if actually_playing:
                    # 割り込み検出 → キューをクリア
                    print("[INFO] 割り込み検出 - 音声キューをクリア")
                    audio.clear_audio_queue()
                    is_playing = False

            elif event_type == "input_audio_buffer.speech_stopped":
                print("[USER] 発話終了")

            elif event_type == "conversation.item.input_audio_transcription.completed":
                transcript = event.get("transcript", "")
                if transcript:
                    print(f"[USER] {transcript}")

            elif event_type == "response.created":
                print("[AI] 発話開始")

            elif event_type == "response.audio_transcript.delta":
                delta = event.get("delta", "")
                print(delta, end="", flush=True)

            elif event_type == "response.audio_transcript.done":
                print()

            elif event_type == "response.audio.delta":
                if not is_playing:
                    print("[INFO] 音声再生開始")
                is_playing = True
                audio_content = base64.b64decode(event.get("delta", ""))
                # キューに追加（ブロッキングしない）
                audio.queue_audio(audio_content)

            elif event_type == "response.audio.done":
                is_playing = False
                print("[INFO] 音声再生完了")

            elif event_type == "response.done":
                is_playing = False
                response = event.get("response", {})
                status = response.get("status")
                if status == "cancelled":
                    details = response.get("status_details", {})
                    reason = details.get("reason", "unknown")
                    print(f"[INFO] レスポンスキャンセル (理由: {reason})")

            elif event_type == "error":
                error = event.get("error", {})
                print(f"[ERROR] {error.get('message', '不明なエラー')}")

    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"[ERROR] 受信エラー: {e}")


async def main():
    if not OPENAI_API_KEY:
        print("エラー: OPENAI_KEY 環境変数が設定されていません")
        sys.exit(1)

    print("=" * 50)
    print("Voice-to-Voice 対話システム")
    print("=" * 50)
    print("マイクに向かって話しかけてください。")
    print("終了するには Ctrl+C を押してください。")
    print("=" * 50)

    audio = AudioHandler()
    audio.start_streams()

    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "OpenAI-Beta": "realtime=v1"
    }

    try:
        async with websockets.connect(REALTIME_API_URL, additional_headers=headers) as ws:
            print("[INFO] OpenAI Realtime APIに接続しました")

            # セッション設定
            session_update = {
                "type": "session.update",
                "session": {
                    "modalities": ["text", "audio"],
                    "instructions": "あなたは親切で有能なアシスタントです。日本語で会話してください。簡潔に回答してください。",
                    "voice": "alloy",
                    "input_audio_format": "pcm16",
                    "output_audio_format": "pcm16",
                    "input_audio_transcription": {
                        "model": "gpt-4o-transcribe",
                        "language": "ja"
                    },
                    "turn_detection": {
                        "type": "semantic_vad",
                        "eagerness": "low"
                    }
                }
            }
            await ws.send(json.dumps(session_update))

            # 送信タスクと受信タスクを並行実行
            await asyncio.gather(
                audio_sender(ws, audio),
                event_handler(ws, audio)
            )

    except websockets.exceptions.ConnectionClosed as e:
        print(f"[INFO] 切断されました: {e}")
    except Exception as e:
        print(f"[ERROR] {e}")
    finally:
        audio.close()
        print("[INFO] クリーンアップ完了")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n終了します。")
