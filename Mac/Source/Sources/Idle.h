#pragma once
#include <CoreGraphics/CoreGraphics.h>

// Query elapsed time only; never install an event tap or read keystrokes.
static inline double LifeLogIdleSeconds(void) {
    double session = CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType);
    double hardware = CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateHIDSystemState, kCGAnyInputEventType);
    return session < hardware ? session : hardware;
}

