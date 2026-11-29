# Meerkat Circle for Garmin (Connect IQ / Monkey C)

Connect IQ watch app for LTE Garmins (`Forerunner 945 LTE`, `Fenix 8 Pro LTE`) and Bluetooth-bridged Garmins (`Fenix`, `Forerunner`, `Epix`, `Venu`).

## Setup (No Typing on the Watch!)
1. In the Meerkat Circle phone or web app, open **Care & Watch → Pair Smartwatch → Garmin** and tap **Generate 6-Letter Watch Code**.
2. Open the **Garmin Connect IQ** app on your phone → **Meerkat Circle → Settings** → paste the 6-letter Watch Code and tap Save.
3. Launch **Meerkat Circle** on your Garmin watch — it automatically exchanges the code for a scoped `checkin_token` and begins sending GPS, speed, heart rate, and battery % every 60 seconds during your walk/run/ride.

## Controls on the Watch
- **SELECT / START:** Send instant **I'm Here ✓** check-in with live GPS + heart rate.
- **MENU / HOLD UP (2x):** 2-step **Emergency SOS** alert to your entire Family Circle.

## Build with Connect IQ SDK
```bash
monkeyc -f monkey.jungle -o bin/MeerkatCircle.prg -d fr945lte -y developer_key.der
```
