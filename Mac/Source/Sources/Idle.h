#pragma once
#include <CoreGraphics/CoreGraphics.h>

// Query elapsed time only; never install an event tap or read keystrokes.
static inline double LifeLogIdleSeconds(void) {
    return CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType);
}

