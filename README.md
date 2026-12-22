# Padlight

Padlight turns an APC mini mk2 MIDI controller into a desk lamp on Windows. This is the free version.

![Padlight window](shots/window.png)

## Controls

| On the controller | What it does |
| --- | --- |
| Track buttons 1 to 3 | Solid, Gradient, Breathe |
| Track button 8 | Off |
| Scene buttons | Color, top to bottom: warm white, amber, magenta, red, teal, blue, green, violet |
| Faders 1 to 4 | Color, color strength, speed, spread |
| Master fader | Brightness |
| Pads | Tap for a ripple |

You can also click the buttons and drag the faders in the window. Close the window and the pads turn off. Settings are saved in `%APPDATA%\Padlight Free`.

## Running it

Padlight needs Python 3 on Windows and nothing else. It talks to the controller through Windows' own MIDI functions.

```
pythonw padlight.pyw
```

Add `--min` to start it minimized.

## Notes

Ableton and Padlight both set the pad colors, so close Padlight while Ableton is using the controller.

The first APC mini has single-color pads, so Padlight works only with the mk2.

The controller drops pad colors past about 32 pads in one message, so Padlight sends four messages of 16 pads each frame.

Padlight is an independent project. It is not made by or affiliated with Akai Professional. APC is a trademark of Akai Professional.

## License

Padlight Free is free to download and use for yourself. Selling it or sharing copies of it is not allowed. See [LICENSE](LICENSE).
