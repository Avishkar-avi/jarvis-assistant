import asyncio, io, json, os, time, wave
import numpy as np
import requests, websockets
import openwakeword
from openwakeword.model import Model
from google import genai
from google.genai import types

LAT, LON, CITY = 28.61, 77.21, "New Delhi"   # change to your city
SILENCE = 500                                # raise if the room is noisy
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
openwakeword.utils.download_models()

def make_wav(pcm, rate):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()

def weather():
    try:
        url = ("https://api.open-meteo.com/v1/forecast"
               f"?latitude={LAT}&longitude={LON}"
               "&current=temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m")
        return requests.get(url, timeout=5).json()["current"]
    except Exception:
        return "unavailable"

def think(pcm):
    prompt = (
        "You are Jarvis, a home voice assistant. Listen to the audio. "
        "Reply in the speaker's language, in at most 2 short sentences. "
        "Devices: fan, light, tv, plug. Only add a command if clearly asked. "
        f"City: {CITY}. Time: {time.ctime()}. Weather now: {weather()}. "
        'Return JSON: {"reply": "...", "screen": "short English text", '
        '"commands": [{"device": "fan", "state": "on"}]}')
    r = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=[types.Part.from_bytes(data=make_wav(pcm, 16000), mime_type="audio/wav"), prompt],
        config={"response_mime_type": "application/json"})
    return json.loads(r.text)

def speak(text):
    r = client.models.generate_content(
        model="gemini-3.8-flash-lite-tts",
        contents=text,
        config={"response_modalities": ["AUDIO"],
                "speech_config": {"voice_config": {"prebuilt_voice_config": {"voice_name": "Kore"}}}})
    data = r.candidates[0].content.parts[0].inline_data.data
    if data[:4] == b"RIFF":
        with wave.open(io.BytesIO(data)) as w:
            data = w.readframes(w.getnframes())
    return data

async def handle(ws):
    print("ESP32 connected")
    wake = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
    buf, speech, listening = b"", b"", False
    heard, quiet, start = False, 0.0, 0.0

    async def send(**msg):
        await ws.send(json.dumps(msg))

    async for chunk in ws:
        if not listening:
            buf += chunk
            while len(buf) >= 2560:
                frame, buf = buf[:2560], buf[2560:]
                score = max(wake.predict(np.frombuffer(frame, np.int16)).values())
                if score > 0.5:
                    listening, speech, buf = True, b"", b""
                    heard, quiet, start = False, 0.0, time.time()
                    await send(type="show", text="Listening...")
                    break
            continue

        speech += chunk
        samples = np.frombuffer(chunk, np.int16).astype(float)
        if np.sqrt(np.mean(samples ** 2)) > SILENCE:
            heard, quiet = True, 0.0
        else:
            quiet += len(samples) / 16000
        if not ((heard and quiet > 1.2) or time.time() - start > 8):
            continue

        listening = False
        await send(type="busy")
        await send(type="show", text="Thinking...")
        try:
            result = await asyncio.to_thread(think, speech)
            print(result)
            for c in result.get("commands", []):
                await send(type="relay", device=c["device"], state=c["state"])
            await send(type="show", text=result.get("screen", "OK"))
            audio = await asyncio.to_thread(speak, result["reply"])
            for i in range(0, len(audio), 1024):
                await ws.send(audio[i:i + 1024])
                await asyncio.sleep(0.018)
            await asyncio.sleep(0.5)
        except Exception as e:
            print("Error:", e)
            await send(type="show", text="Error, check PC")
            await asyncio.sleep(2)
        wake.reset()
        await send(type="idle")

async def main():
    async with websockets.serve(handle, "0.0.0.0", 8765):
        print("Jarvis server running on port 8765")
        await asyncio.Future()

asyncio.run(main())
