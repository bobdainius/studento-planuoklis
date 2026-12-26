# Studento planuoklis

Šiame rinkinyje pateikiame studento tvarkaraščio apdorojimo, egzaminų planavimo ir duomenų analizės kodą. Pavyzdžiai veikia vietoje su išgalvotais įrašais. Papildomų bibliotekų ir interneto ryšio nereikia.

## Kaip paleisti

Atverkite terminalą šiame aplanke. Tvarkaraščiui paleisti reikia „Node.js“ 18 arba naujesnės versijos. Kitiems dviem pavyzdžiams reikia „Python“ 3.10 arba naujesnės versijos.

```text
node demo.cjs
node patikra.cjs
python -B sesija/patikra.py
python -B tyrimas.py
```

Jei kompiuteryje „Python“ paleidžiate komanda `py` arba `python3`, ją naudokite vietoj `python`.

## Ką parodo pavyzdžiai

1. **Paskaitų tvarkaraštis.** Modulis `studento.cjs` atrenka grupės įrašus, A ir B savaitėms priskiria datas ir palygina dvi tvarkaraščio versijas. Demonstracijoje pirmoji paskaita perkelta į nuotolį, jos laikas 20 minučių sutampa su kita paskaita. Kitą pirmadienį vyksta egzaminas. Aštuonios patikros apima ir egzaminų santrumpas bei pogrupius.
2. **Egzaminų planavimas.** Modulis `sesija/planner.py` planuoja egzaminus pagal datas, grupes, dėstytojų užimtumą ir auditorijas. Trys patikros nagrinėja dvi išgalvotas grupes ir dvylika egzaminų. Sutrumpinus sesiją iki dienos, dešimt egzaminų lieka nesuplanuoti. Pažymėjus visus šešis vienos grupės egzaminus kaip sunkius lieka penkios neišvengiamos poros.
3. **Tyrimas.** Programa `tyrimas.py` sugeneruoja 300 įrašų ir palygina laiko taisyklę su dviem logistinės regresijos variantais. Mokoma 40 epochų, tikrinama penkiomis dalimis. Rezultatai priklauso nuo dirbtinai sukurtų duomenų ir neatkartoja ataskaitos skaitinių rezultatų.

## Ribos

Tai iš projekto atrinkti modulių pavyzdžiai. Čia nėra visos programėlės sąsajos, diegimo failų, tikrų tvarkaraščių, asmens duomenų ar tiesioginių jungčių su studijų sistemomis. Bandomasis A ir B savaičių kalendorius galioja nuo 2031 m. vasario 3 d. iki rugpjūčio 31 d.
