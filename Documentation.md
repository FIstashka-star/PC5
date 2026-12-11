# DatsEscape

Возьмите под своё командование отряд из 5 мышей и отправляйтесь покорять лабиринт. Исследуйте его закоулки, находите и примеряйте полезные предметы, собирайте монеты и, конечно же, сыр.

По пути вам будут встречаться отряды соперников, у которых, по совершенно случайному совпадению, те же интересы, что и у вас. Вы можете выбрать путь мирного сосуществования или при удобном случае «позаимствовать» их находки.

Какую стратегию выбрать и на что готовы пойти ваши подопечные ради победы — решать только вам\!

## Важная информация

1\. Знак **(\!)** отмечает правила, из\-за которых выполнение команды бота может привести к неожиданному результату.

2\. При расхождении документации с фактическим поведением игры приоритет имеет текущая логика игрового сервера, если организаторами не объявлено иное.

3\. Несмотря на предварительное тестирование, в ходе игры могут возникнуть непредусмотренные ситуации, ошибки и комбинации игровых механик. Для сохранения соревновательного баланса и соответствия игры её изначальному замыслу организаторы оставляют за собой право оперативно вносить изменения в игровую логику, правила, баланс и состояние игрового мира непосредственно в ходе соревнования.

4\. Ситуации, не предусмотренные настоящими правилами, рассматриваются организаторами индивидуально с учётом обстоятельств и интересов соревнования в целом. Решения организаторов по таким ситуациям являются окончательными.

5\. Об обнаруженных ошибках сообщайте в топик «Поддержка», указывая тег бота **@DatsHackathonsBot**. Существенные изменения игровой логики, правил и баланса публикуются в новостях.

6\. Мультиаккаунты запрещены. За их использование организаторы вправе дисквалифицировать команду.

7\. В игре действует ограничение на количество запросов к API — 3 запроса в секунду. Ограничение применяется к токену, а не к IP-адресу. Одна из ваших задач — оптимизировать работу с API, чтобы успевать выполнять необходимые запросы в рамках игрового хода, не превышая установленный лимит. Как пример \- вы можете использовать HTTP вместо HTTPS, чтобы сэкономить драгоценные доли секунды при установлении соединения.

## Полезные ссылки

Тестовый сервер — https\://games-test.datsteam.dev

Прод сервер — https\://games.datsteam.dev

Swagger / API — https\://games.datsteam.dev/static/ratrace/docs/openapi/

Статистика — [https\://gamethon.datsteam.dev/datsescape/stats](https://gamethon.datsteam.dev/datsescape/stats)

## 

## 

## Ход и раунд

Ориентиры для финала — около трёх часов с техническими перерывами по 5 минут, по 20 минут на раунд. Плановая длительность хода — 1.5 секунды, по итогам тестовых раундов её могут изменить.

Длительность раунда \- 900 ходов, по итогам тестовых раундов её могут изменить. 

Каждый раунд начинается на новой карте с нулевым счётом. Отряд появляется при первом запросе арены. В течение хода бот команды читает состояние арены и отправляет действия отряда одним запросом для текущего раунда и хода. Одним запросом отдаются команды каждой мыши. Без команды мышь ждёт на месте.

**Расписание раундов**

**(\!)** Можно получить по API /api/rounds. Детали по нему указаны в конце текущего документа. В свагере нет этого API. Для тестовых и финальных раундов используйте соответствующий домен.

## Карта и обзор

Лабиринт круглый. Выход находится в центре, стартовые зоны — по краю. Два кольцевых коридора проходят у внешней границы и примерно на половине радиуса. Из стартовой зоны можно выйти, войти снаружи в любую стартовую зону нельзя. При генерации ловушки размещаются вне спавнов и области, достижимой от них примерно на 19 клеток в сторону центра.

Мышь видит перед собой сектор **180°** без ограничения дальности, включая клетки прямо по бокам. Ближайшие стены и другие мыши видны и закрывают клетки за собой (рис. 1).

Если мышь находится у края стены и ориентирована параллельно ей, её область обзора расширяется: к обзору из текущей позиции добавляется обзор из клетки на один шаг вперёд (рис. 2).

**Рис. 1                                                   Рис. 2**

**![][image1]**![][image2]

**(\!)** Сервер объединяет текущий обзор отряда. Промежуточные точки маршрута не открывают карту. У видимого противника известны позиция, направление головы, точные здоровье и груз, экипировка, последние 4 клетки маршрута, эффекты и таймеры. API также сообщает, какие ваши мыши его видят. За пределами обзора эти сведения перестают обновляться.

## Отряд и поход

В начале похода все 5 мышей появляются вместе. У каждой 100 здоровья (HP), голова направлена вверх, груз и слоты пусты.  
При эвакуации мышь сдаёт монеты и покидает карту. Оставшиеся сыр и экипировка пропадают. При смерти всё, что она несла и носила, выпадает в мешок на клетке гибели. Вещи в мешке может подобрать любая мышь.

**Спавн.**

Первые 10 ходов после появления отряда мыши могут находиться в стартовой зоне без получения урона за задержку. Начиная с 11-го хода каждая мышь, оставшаяся в стартовой зоне, в начале каждого хода теряет 10% от своего максимального HP.

После выхода из стартовой зоны мышь получает иммунитет к атакам соперников. Иммунитет действует в течение 5 ходов с момента выхода или до первой атаки соперника этой мышью — в зависимости от того, что произойдёт раньше.

**Отзыв отряда.**

Если в начале хода на карте осталось не более 3 ваших мышей, вы можете отозвать их всех. В этом случае мыши пропускают свои действия и удаляются с карты.

Эта механика может быть полезна, если команда считает, что возвращение в игру полного отряда принесёт больше пользы, чем потенциальная добыча оставшихся мышей, даже с учётом штрафа за их отзыв.

**Следующий поход.**

Когда на карте не осталось ни одной вашей мыши, весь отряд ждёт 5 ходов и появляется вместе в случайной подходящей стартовой зоне. Если места нет, сервер повторяет попытку каждый ход.

## Действия и порядок хода

Для каждой мыши можно выбрать одно из следующих действий: ожидание, поворот на месте, лечение, обычное движение или атакующий рывок. Подбор добычи происходит автоматически, а замену надетого предмета можно указать в рамках того же хода.

Порядок обработки действий сервером:

1\. Срабатывают активные ловушки, на которых находятся мыши.

2\. Начисляется урон за задержку в стартовой зоне.

3\. Мыши поворачиваются на месте или восстанавливают здоровье.

4\. Выполняются все атакующие рывки и срабатывают ловушки на пути их следования.

5\. Одновременно наносятся все удары после атакующих рывков.

6\. Выполняется отзыв выживших мышей, для которых он был запрошен.

7\. Оставшиеся мыши выполняют обычное движение по заданным маршрутам. Сервер применяет эффекты ловушек на их пути, затем — урон от шаров.

8\. Выжившие мыши подбирают добычу на конечных клетках своих маршрутов и сдают монеты на выходе. Сервер завершает походы, начисляет штрафы, восстанавливает отряды, обновляет таймеры и пополняет ресурсы.

**(\!)** Поворот на месте может изменить сторону, с которой мышь получит удар. Избежать удара с помощью обычного движения в текущем ходу невозможно, поскольку оно выполняется уже после обработки атакующих рывков и нанесения ударов.

## Маршрут и столкновения

Обычное движение — до **5 шагов** за ход. Каждый шаг ведёт в соседнюю клетку по стороне. Можно поворачивать, идти назад и в “невидимые” клетки. Голова поворачивается вдоль последнего выполненного шага. При пустом пути мышь остаётся на месте и сохраняет направление.

**Пример.** Из (10, 7\) путь \[\[11,7\], \[12,7\], \[12,8\]\] делает три шага. Если (12, 8\) оказалась стеной, мышь остановится в (12, 7), глядя вдоль \+X.

Диагональ, разрыв или превышение длины делают команду мыши недопустимой целиком. Корректный путь обрезается перед стеной, границей или входом в спавн. Активная стационарная ловушка ограничивает путь своей клеткой и срабатывает, только если мышь действительно до неё дошла.

Сквозь союзников и противников можно проходить. Для рывков и обычного движения сервер отдельно разрешает споры за конечную клетку. Преимущество у кратчайшего из оставшихся путей. Остальные укорачиваются на один шаг. Если кратчайших несколько, шаг теряют все претенденты. Сервер повторяет проверку одновременно для всех конфликтов, пока конечные клетки не станут разными. Стоящая мышь сохраняет клетку.

## Атакующий рывок

Рывок по своей механике практически идентичен обычному передвижению, но позволяет преодолеть большее расстояние. Базовая дальность рывка — 8 клеток, при расходовании 1 кусочка сыра — 11 клеток. По завершении рывка направление головы мыши остаётся таким же, как и в момент его начала.

Рывок доступен только в том случае, если цель находится в поле зрения мыши на момент начала хода. Рывок в пустую клетку или в сторону цели, находящейся вне поля зрения, невозможен.

В **path** укажите маршрут до клетки, из которой цель окажется прямо перед головой мыши, а затем добавьте клетку, в которой цель находится на момент начала хода. Последняя запись обозначает цель удара — мышь в эту клетку не перемещается. Если цель уже находится прямо перед головой, достаточно указать только её клетку.

**Пример.**

Мышь находится в клетке (0, 0), смотрит вдоль \+X и видит соперника в клетке (9, 0). При базовой дальности рывка она может пройти 8 клеток, остановиться в клетке (8, 0\) и нанести удар по сопернику.

Атакующая мышь наносит удар только прямо перед собой. Величина урона зависит от направления удара относительно головы цели:

\- Спереди — 20 HP.

\- Сбоку — 30 HP.

\- Сзади — 50 HP.

При соблюдении всех условий удар гарантированно попадает в цель, однако защита может поглотить урон. Поскольку удары наносятся одновременно, возможно взаимное уничтожение мышей.

Время восстановления рывка — 4 хода. Если рывок выполнен на ходу N, следующий рывок будет доступен на ходу N \+ 4\. Это правило распространяется и на рывки без перемещения.

**(\!)** Если удар не состоялся или рывок был прерван срабатыванием люка либо телепорта, потраченный на усиление сыр не возвращается, а время восстановления рывка отсчитывается в обычном порядке. Это правило действует, даже если ловушка прервала рывок до выполнения первого шага.

**(\!)** Клетка цели не учитывается при расчёте дальности рывка. Дальность определяет максимальное количество шагов, которые мышь может совершить до нанесения удара.

## Добыча и экипировка

Живая мышь автоматически подбирает экипировку, монеты и сыр только с конечной клетки. Экипировка занимает соответствующие слоты автоматически. По умолчанию мышь может переносить — **5 монет и 2 кусочка сыра**. Если мышь погибает \- все вещи из нее выпадают в виде мешочка, содержимое которого скрыто от остальных.

**Лечение сыром.**

Укажите целое число кусочков от 1 до имеющегося запаса. Каждый восстанавливает 50 HP, но не выше максимума. При неполном здоровье тратятся все выбранные кусочки, даже если одного хватило бы. При полном здоровье сыр сохраняется, действие пропускается.

**Экипировка**

**Кепка** \- полностью поглощает урон от ловушки и сразу уничтожается.

**Броня \-** полностью поглощает один удар от мыши соперника, после чего уничтожается.

**Сапоги \-** дают \+2 шага обычного движения/рывка.

**Пояс \-** увеличивает вместимость монет и сыра на 2\.

## Ловушки

Стационарные ловушки скрыты до срабатывания. Срабатывание ловушки будет зафиксировано в логе. После срабатывания в ходу N они отключаются для всех на остаток хода и ещё пять полных ходов. В начале **N \+ 6** ловушка снова становится активной. Если в момент активации на ней стоит мышь \- будет применен эффект ловушки.

**Люк.** Прерывает движение и атаку. Наносит урон в 50% от максимального здоровья.

**Телепорт.** Прерывает движение и атаку. Переносит в случайную свободную проходимую клетку в радиусе 10\.

**Катящийся шар.** Виден в обзоре. Катается от стенки до стенки со скоростью 6 клеток в ход. При столкновении с мышью наносит ей 75%(от max hp) урона. Столкновением считается любое пересечение путей мыши и шара в один ход.

## Очки и победитель

**Эвакуация.**

Чтобы провести эвакуацию необходимо зайти в особый телепорт в самом центре карты.  
Команда получает по 1 очку за каждую эвакуированную мышь и по 15 очков за каждую монету, которые переносили мыши. Все остальные вещи уничтожаются.  
После эвакуации последней мыши \- у команды появляется новый набор мышей на рандомном спавне.

**Бой.**

За мышь, погибшую от ударов, 1 очко получает команда с единственным наибольшим суммарным уроном по ней в смертельной фазе ударов. Считается урон после защиты. При равенстве максимума и при гибели от ловушки очко не получает никто.

**Потери.**

Каждый раз как с карты исчезает последняя мышь команды производится расчет штрафных очков. Формула расчета: **ceil(S × 0,005 × L)**. S — текущий счёт раунда после начислений этого хода. L — число погибших и отозванных в этом походе.

При S \= 105 и L \= 3 штраф равен 2, остаётся 103 очка.

**Конец раунда.**

Последний ход обрабатывается полностью. Несданные монеты сгорают. В незавершенном походе штраф спишут только за уже погибших и отозванных. Живые, оставшиеся на карте, число потерь не увеличивают.

**Место в раунде.**

Команды располагаются по убыванию игровых очков. За занятое место каждая команда получает турнирные баллы по **таблице 1**. Команды с одинаковым счётом распределяют места по следующим критериям:

1. Команда, победившая больше мышей соперников.  
2. Команда, потерявшая меньше своих мышей.  
3. Команда, чьи мыши суммарно прошли меньший путь.

**Итог финала.**

Побеждает команда с наибольшей суммой турнирных баллов за финальные раунды. Тестовые раунды в зачёт не входят. При равной сумме турнирных баллов сравнивается дополнительные показатели за все финальные раунды по порядку:

4. Команда, победившая больше мышей соперников.  
5. Команда, потерявшая меньше своих мышей.  
6. Команда, чьи мыши суммарно прошли меньший путь.

## Активный участник.

Активным участником считается та команда, чьи мыши за раунд прошли более 500 клеток. В половине(округление вверх) финальных раундов.

## Достижения.

**Бег по кругу**  
Условие \- преодолеть наибольшее расстояние по первому кольцу. В зачёт идёт расстояние, пройденное одной мышью за один забег. Результаты разных забегов и разных мышей не суммируются. Если несколько команд покажут одинаковый максимальный результат, победитель среди них будет выбран случайным образом.  
Доступно в финальном раунде № 1\.

**Счастливчик**  
*Не обязательно быть лучшим, чтобы получить приз. Особенно когда ты любимец судьбы.*  
Условие \- занять 77 место в раунде.  
Доступно в финальном раунде № 2\.

**Одной больше одной меньше**  
Условие \- Больше всех мышей погибло от шаров. Если несколько участников \- то выбираем 1 рандомно.  
Доступно в финальном раунде № 3\.

## 

## 

## Приложение

**Таблица 1\. Баллы за место**

При **0 игровых очков** команда получает **0 турнирных баллов** независимо от места.

| № | баллы | № | баллы |
| ----- | ----- | ----- | ----- |
| 1 | 150 | 27 | 24 |
| 2 | 114 | 28 | 23 |
| 3 | 89 | 29 | 22 |
| 4 | 69 | 30 | 21 |
| 5 | 58 | 31 | 20 |
| 6 | 50 | 32 | 19 |
| 7 | 44 | 33 | 18 |
| 8 | 43 | 34 | 17 |
| 9 | 42 | 35 | 16 |
| 10 | 41 | 36 | 15 |
| 11 | 40 | 37 | 14 |
| 12 | 39 | 38 | 13 |
| 13 | 38 | 39 | 12 |
| 14 | 37 | 40 | 11 |
| 15 | 36 | 41 | 10 |
| 16 | 35 | 42 | 9 |
| 17 | 34 | 43 | 8 |
| 18 | 33 | 44 | 7 |
| 19 | 32 | 45 | 6 |
| 20 | 31 | 46 | 5 |
| 21 | 30 | 47 | 4 |
| 22 | 29 | 48 | 3 |
| 23 | 28 | 49 | 2 |
| 24 | 27 | 50 | 0 |
| 25 | 26 | 51 | 0 |
| 26 | 25 | … | 0 |

## 

## 

## 

## 

## 

## 

## **Игровой API**

В начале хода прочитайте состояние через `GET /api/arena`, затем отправьте действия отряда одним запросом `POST /api/move`. Когда ход сменится, снова запросите арену и проверьте, где оказалась каждая мышь. Подробности событий доступны в `GET /api/logs`.

**Тестовый сервер**　[https\://games-test.datsteam.dev](https://games-test.datsteam.dev)  
**Игровой сервер**　[https\://games.datsteam.dev](https://games.datsteam.dev)

В каждом запросе передавайте токен команды в заголовке `X-Auth-Token`. В примерах `$TOKEN` — переменная с вашим токеном.

### **GET /api/arena — получить состояние отряда**

Запрос без параметров и тела. Сервер возвращает состояние ваших мышей, видимую часть карты и результаты предыдущего хода. Пустые списки могут отсутствовать в JSON. Если поля enemy, moves или trapEvents нет, бот может обработать его как пустой массив.

`curl -H "X-Auth-Token: $TOKEN" https://games-test.datsteam.dev/api/arena`

**Раунд и ход.** `roundId` меняется с появлением новой карты. `turnNo` — текущий ход, `nextTurnIn` — сколько секунд осталось до следующего.

**Свои и чужие мыши.** В `mice[]` найдите `id`, позицию `position`, направление головы `facing` и скорость `speed` с учётом сапог. `hp` — здоровье, `pocket` — монеты и сыр, `equipment` — надетые предметы. В `enemy[]` у каждого видимого противника есть `seenBy` — ID ваших мышей, которые видят его лично.

**Карта и добыча.** В `cells` лежат координаты видимых проходимых клеток, в `walls` — стен. Координаты имеют вид `[x, y]`. В coins и cheese каждая запись `[x, y]` обозначает одну лежащую на земле монету или один кусочек сыра соответственно. В bags отображаются мешки с добычей и любые предметы экипировки на земле, даже одиночные. Издалека у мешка видно только поле position. Когда одна из ваших мышей стоит на этой клетке, в bags также видны типы и количество оставшихся предметов.

**Ловушки.** В `traps` видны катящиеся шары. В `trapEvents` приходят ловушки, которые ваши мыши активировали в прошлом ходу, включая скрытые люки и телепорты.

**Пример ответа, фрагмент.** У мыши пять шагов. Для следующего запроса понадобятся её ID, текущая позиция, раунд и ход.

`{`  
  `"roundId": "7-3f9a1c", "turnNo": 125, "nextTurnIn": 0.6,`  
  `"mice": [{"id": "mouse-1", "position": [10, 7], "speed": 5}]`  
`}`

### **POST /api/move — отправить действия на ход**

Отправьте JSON с заголовком `Content-Type: application/json`. Передавайте `roundId` и `turnNo` из только что полученного состояния арены. Если указать другой раунд или прибавить единицу к номеру хода, сервер отклонит запрос. В `mice[]` включите по одной команде на мышь с её `id`. Пропущенная мышь ждёт. Для ответов HTTP 200 и 400 Swagger задаёт одну схему с полями code и errors.

**Движение.** В `path` перечислите все клетки по порядку, начиная с первого шага. Соседние клетки должны иметь общую сторону. Для обычного движения предел равен `speed`. Подставьте в команду значения roundId, turnNo и id из своего ответа /api/arena.

`curl https://games-test.datsteam.dev/api/move \`

  `-H "X-Auth-Token: $TOKEN" \`

  `-H "Content-Type: application/json" \`

  `-d '{"roundId": "7-3f9a1c", "turnNo": 125,`

       `"mice": [{"id": "mouse-1", "path": [[11,7], [12,7], [12,8]]}]}'`

**Поворот или лечение.** Для поворота на месте укажите `facing` без пути (`up`, `down`, `left`, `right`). Для лечения укажите `heal` — целое число кусочков сыра — без `path` и `facing`.

**Рывок.** В `target` передайте `enemy[].id` противника, у которого в `seenBy` есть ID атакующей мыши. Завершите `path` клеткой цели. Последний шаг должен совпадать с направлением головы. Мышь остановится перед целью, поэтому в дальность входят только шаги до этой клетки остановки. `boost: true` увеличивает дальность за сыр.

**Отзыв.** Передать `recall: true.`

**Как проверить результат.** HTTP 200 означает, что запрос принят. Когда `turnNo` сменится, найдите мышь по `mouseId` в `moves[]` ответа арены. Например, если третья клетка пути оказалась стеной, результат будет выглядеть так.

`{"mouseId":"mouse-1", "requested":3, "steps":2,`  
 `"completed":false, "reason":"wall", "position":[12,7]}`

Следующий путь начинайте из `[12,7]`. При HTTP 400 проверьте поля `code` (число) и `errors` (массив строк). Если устарел ход, запросите арену заново и пересчитайте действия.

### **GET /api/logs — прочитать журнал команды**

Запрос без параметров и тела. Ответ — массив событий с двумя строковыми полями. `time` — время записи, `message` — текст. Журнал помогает выяснить причину, если в `moves[]` пришло `reason: "invalid"`.

`curl -H "X-Auth-Token: $TOKEN" https://games-test.datsteam.dev/api/logs`

Если событий пока нет, сервер возвращает пустой массив `[]` с HTTP 200\.

**Пример из тестового раунда.** На ходу 1007 бот запросил один шаг вправо из `[702, 819]`. Сервер принял команду и вернул `{"code":0,"errors":[]}`. После расчёта хода в журнале появилась запись.

`[{`  
  `"message": "mouse 097f8d06-1831-4e7b-a869-da71a6a71e18 move truncated at [703 819]: wall (0/1 steps)",`  
  `"time": "2026-12-11T10:36:52.613460496Z"`  
`}]`

`wall (0/1 steps)` означает, что клетка `[703, 819]` занята стеной. В состоянии арены на ходу 1008 у этой мыши в `moves[]` указаны `requested: 1`, `steps: 0` и `reason: "wall"`. Мышь осталась в `[702, 819]`.

### **GET /api/rounds — получить расписание раундов**

Запрос без параметров и тела возвращает список раундов и текущее время сервера. Чтобы найти текущий раунд, выберите в `rounds[]` запись со статусом `active`. Завершённые раунды имеют статус `finished`.

`curl -H "X-Auth-Token: $TOKEN" https://games-test.datsteam.dev/api/rounds`

**HTTP 200\.** Фрагмент ответа тестового сервера с одним раундом.

`{`  
  `"eventId": "01a1f440-20c3-76fe-8bd4-120a6d6c2bce",`  
  `"now": "2026-12-11T12:32:49.388215429Z",`  
  `"rounds": [{`  
    `"name": "ratrace-test-1192", "status": "active",`  
    `"startAt": "2026-12-11T12:20:00Z",`  
    `"endAt": "2026-12-11T12:40:00Z",`  
    `"duration": 1200, "repeat": 9998797`  
  `}]`  
`}`

`eventId` — идентификатор события, `name` — название раунда. Время начала `startAt`, окончания `endAt` и время сервера `now` указаны в UTC. Длительность `duration` измеряется в секундах.

**HTTP 400\.** Если пропустить заголовок `X-Auth-Token`, тестовый сервер возвращает ошибку.

`{"error":"token is required","errCode":1}`

[image1]: <data:image/png;base64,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>

[image2]: <data:image/png;base64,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>