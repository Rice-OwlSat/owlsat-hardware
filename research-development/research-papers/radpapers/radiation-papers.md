A few key questions to answer with this research:
- Our core components are an RP2350B using a AS3016204 STT-MRAM IC from Avalanche Technologies as NVM. What failures should we be concerned about here?
- What values for radiation-related measurements should we pay most attention to?
- How much radiation tolerance can we expect from parts that have flown on PyCubed or other CubeSats (or have been tested under beam such as the RP2350)?
- How much radiation tolerance can we expect from AEC-Q100, AEC-Q101, AEC-Q104, and AEC-Q200 qualified parts?
- Our current MRAM decision was based off of the testing that NASA Goddard did of the ASV016204. However, ours is a different part number and the same document says that another Avalanche MRAM failed. Matthew Holliday from NASA used an Everspin MRAM in his testing with the RP2350, which passed the radiation test. The Everspin MRAMs use more current than the Avalanche MRAMs (~50mA vs 200mA for writes) (comparing to Everspin EM016LXQBDH13CS2T). Is there a reason to chnage our current decision or not?
- If there's a part that does not have flight heritage or an AEC-Q100 qualification, how much radiation tolerance can we expect from it?
- Several parts in the EUV measurement subsystem (needs to measure nA currents with sub-pA resolution from 5 EUV photodiodes) are precision analog components such as op amps with extremely low bias current and noise as well as multiplexers with extremely low leakage currents. There will also be some more standard analog components like a PGA and an ADC. Will radiation affect the leakage and bias currents over time? Can we compensate for this? What about the other but less spec-critical analog components?
- For this subsystem, how should we choose the ADC and PGA? Some chips like the AD1671 have been tested by NASA Goddard and have data, but require a parallel interface, and others like the ADS7828 have an I2C interface and have been chosen for the AMSAT LTM-1 but don't have data.
- TPS259621
- Our current mitigation strategy to prevent failure due to SEL is to have several protectors across the satellite - a main protector/current monitor using the ADM1176 (which flew on PyCubed) that can limit current to the entire system, a discrete watchdog and current limiter circuit by the NyanSat team that will restart the entire system if the watchdog reset signal is not applied or if a large overcurrent is detected. There will also be a ADM1176 current monitors/short detector (or TPS259621 eFuse) for each subsystem with PMOS switches that can be turned off by the RP2350 to power cycle unresponsive sensors or to turn off parts of the satellite for power saving.
- Several components such as the solar battery chargers are outside of the protection of the switches. Are they still safe since even if they short due to SEL, the solar panel current will be limited? We may also be able to add PMOS switches to the solar panel inputs in order to cut off the current to reset the device back to normal.
- What are common SEL currents to expect?
- What are some good rules of thumb to follow? Is PMOS more resistant than NMOS? Is BJT more resistant than MOSFET? Will shielding help more sensitive components? 
- What strategies can we use on the software side can we use to mitigate bit errors due to SEUs?
- What error rate can we expect due to radiation in the RP2350's RAM?
- Do we need to be this concerned about radiation-based failures in space?
- Is there a way to determine the likely process node for a part?

Resources we have access to:
- We have a university budget and some connections a hobbyist wouldn't have, but we don't have access to a beam we can test parts on or custom semiconductor manufacturing. Part of the goal for this project is also to contribute to known information about designing a CubeSat with COTS parts, so we preferably also want the parts (other than the ones that need restricted access such as an unlocked GPS module) to be hobbyist-accessible.

Also:
- Summarize the findings and data from the most relevant papers so that we and others can access and search for them more easily.
- List the papers that would be best for further research and reference.
- Summarize the meaning of relevant terms and their importance to the CubeSat (SEU, cross-section, LET, LET_th, SEB, SEGR)


Webpages that can't be downloaded as PDFs
- GitHub Discussion about using the RP2350 in place of the SAMD51 (maholli also uses Everspin MRAM instead of the STT-MRAM by Avalanche Technologies we decided on)
- OBC reliability strategy for CubeSats (doesn't provide a lot of information, but maybe there's something) - https://cavuaerospace.uk/articles/partially-radiation-tolerant-obc-architectures-for-leo-missions-a-cost-optimized-reliability-approach/ 
- https://en.wikipedia.org/wiki/Effects_of_ionizing_radiation_in_spaceflight
- https://en.wikipedia.org/wiki/Single-event_upset
- https://nepp.nasa.gov/radhome/raddatabase/raddatabase.html