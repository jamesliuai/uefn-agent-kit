using { /Verse.org/Simulation }

sample_ui := class:
    Title():string = "Sample Island"
    ShopLine():string = "Unlock the gold trail for 300 coins"
    Note():string = "TODO: final art"
    Quote():string = "She said \"hi\" and left"
    Initial():char = 'S'

    <#>
        An indented comment: "not a literal", and the next line is still inside it.
        @editable HiddenOption:logic = true
    Footer():string = "Made for players"
