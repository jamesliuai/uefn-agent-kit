# A small Verse device for the preflight's tests. It is never compiled; it only has to look like real Verse.
using { /Fortnite.com/Devices }
using { /Verse.org/Simulation }

# A trace switch the sample preflight.toml pins to false.
SampleTrace:logic = false
DebugBanner:logic = false
RoundSeconds:float = 30.0

<# A block comment with a "string" inside it,
   <# nested #> and an @editable FakeField:int = 3 that is not a declaration. #>

# Developer tools: all off for a published island.
sample_debug_config := class<concrete>:
    # Runs every self-test when the game starts.
    @editable
    RunTests:logic = false

    @editable
    LogEvents:logic = false

    @editable
    StartingLevel:int = 0

# Match rules.
sample_rules := class<concrete>:
    @editable
    Rounds:int = 5

    @editable
    DebugSkipIntro:logic = false

    @editable
    Mode:sample_mode = sample_mode.Classic

sample_mode := enum:
    Classic
    Sprint

sample_base_device := class(creative_device):
    @editable SeatCount:int = 8

sample_device := class(sample_base_device):
    @editable Rounds:int = 3
    @editable DebugScreen:int = 0
    @editable
    DebugAutoPlay:logic = false
    @editable {ToolTip := SpeedTip} DebugSpeed:float = 1.0
    @editable Rules:sample_rules = sample_rules{Rounds := 7}
    @editable
    Debug:sample_debug_config = sample_debug_config:
        LogEvents := false
    @editable Greeting:string = "Hello"
    var Score:int = 0
    SeatCount<override>:int = 6

    OnBegin<override>()<suspends>:void =
        # Not declarations: a local and a call inside a function body.
        Local:int = 5
        Print("Welcome! You have {Score} points and {Rounds} rounds")
        Print("Nested {Describe("a {"deep"} string")} done")
