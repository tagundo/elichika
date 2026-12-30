# Elichika docs
Check out the specific documentations on how the server work and on how to do certain things.

## Server implement progress
Quick summary of what works and what doesn't. If you want to see it in a more technical sense, checkout the [endpoints](https://github.com/tagundo/elichika/blob/master/router/endpoints.md) listing.

TODO(docs): Add specific docs for specific contents if necessary.

- [x] Start up / New account
    - [x] Account created upon trying to login, or created using the transfer system.
    - [x] New account will trigger the openning MV and the tutorial mode. The tutorial process all work although some part can be improved.
- [x] Login
    - [x] User can login and play.
    - [x] There are login bonus types like normal login bonus, idol birthday login bonus, and new player login bonus.
- [x] Profile
    - [x] User can customize the profile section.
    - [x] Birthday can be set during tutorial or changed using the WebUI.
- [x] Live show
    - [x] Fully working normal live, skip ticket, and 3DMV mode.
    - [x] Correctly award bond points.
    - [x] You can use your own partner guests. 
    - [x] Drops are handled "correctly"
- [x] Story
    - [x] Fully working, you can read all kind of stories and play story songs.
    - [x] You can start from fresh and progress through the story, unlocking things that would be unlocked by story normally.
- [ ] Gacha
    - [x] Working gacha with one banner for each group.
    - [x] One banner for the normal scouting tickets.
    - [ ] The SR and UR scouting tickets are not implemented as of now.
- [x] Training
    - [x] Training drops insight skills the way the real server did: at most one per run,
      out of the skills the combination of the 3 lessons can give, and more often when the
      combination has a skill exclusive to it.
    - [x] Training drops items, and drops rally megaphone while channel live is on.
    - [x] The rates live in the asset repository, see [updating assets](updating_assets.md)
      if a server that already runs does not pick them up.
    - [x] Fully working Training Item such as Insight Pin & Lucky Charm
    - [x] Insight Bulb are handled "correctly"
- [x] Member bond
    - [x] Working member bond system.
    - [x] Fully working bond board system.
    - [x] Bond stories are unlocked by level once you unlock the bond story feature for one member (get to level 3 bond).
    - [x] Bond songs unlocked at spefiic levels.
- [x] Bond ranking
    - [x] Working bond ranking, but it might be slow if there are a lot of account.
- [ ] Membership (subscription)
    - [x] Keep membership info for imported data.
    - [x] Add default membership for new account.
    - [ ] There is no tracking or veteran reward.
- [x] Shop
    - [x] Working by returning fixed data, there is no intend to implement this further.
- [x] Exchange
    - [x] Working exchanges implementation.
    - [x] Exchange data depends on the database, by default it has items that was in the global server at the EOS.
- [x] School idol / Practice
    - [x] Fully working card grade up, level up, and practice system.
- [x] Accessories
    - [x] Fully working accessory power up system.
    - [x] Accesory drops from live and can be exchanged in shop.
    - [x] The WebUi functionality to add accessory is still there for accessory that are limited or can't be dropped, if you wish to get them
- [x] Channel
    - [x] Working channel system with ranking reward and reward.
- [x] Present box
    - [x] Working present box.
    - [x] All items that are sent to present box should be there, but there might be mistakes.
- [x] Goal list
    - [x] Working daily / weekly goals that reset correctly.
    - [x] Working goals tracking for free goals that are available at EOS
    - [ ] Some other event exclusive goals are not implemented, they might be revived later on.
- [x] Notices / news
    - [x] The server owner can write notices with a title and a text in the admin WebUI.
    - [x] The details of a scouting banner show its rates.
- [x] Social (friends)
    - [x] Working social system.
    - [x] Working bad word checker.
- [x] Title List
    - [x] Stored and fetch from database.
    - [x] Title is added through user content system.
    - [x] User can obtain title through goals and suchs
- [x] Datalink
    - [x] The datalink system is used as account creation / account transfer, things should work properly.
    - [x] Password is stored using bcrypt, so no worry of leaking password. 
- [x] Daily theater
    - [x] Working daily theater server code. 
    - [x] Working Global client with the feature enabled.
    - [x] Japanese text use network log or transcript, English text use translation (thanks to [SIFAStheatre](https://twitter.com/SIFAStheatre) and [Idol Story](https://twitter.com/idoldotst))
    - [x] A different episode every day.
    - [ ] Korean and Chinese (zh) translation is not avaialble, the English text is used instead.
- [x] User model
    - [x] Working user model.
    - [x] Working LP and AP recovery system (in original resource setting)
- [x] DLP
    - [x] Working DLP that also track voltage ranking
    - [x] User can reset DLP progress, the used cards and the ranking scores using the WebUi.
- [ ] Event
    - [x] Working marathon (story/point reward) event handling, with the first event available.
    - [ ] Event goals / gacha are not available.
    - [ ] Other marathon events also have missing assets that need to be remade.
    - [ ] There are also some other limitation/defect due to the current design.
    - [ ] Mining (exchange) event.
    - [ ] SBL event.
    - [ ] Voltage ranking event.
- [ ] Adding New Content
    - [x] Use generate random ID if variable is None & hash uint32 asset path.
	- [x] Custom unique ID variable.
		- Expect DLP
    - [x] Zip installation method.
    - [x] Working Encryption data by default key is 0.
    - [x] Adding table same as official.
    - [X] Working downloadable asset.
	- [x] Costume
		- There is no way build assetbundle costume.
		- Alternate color not supported.
		- Custom physics would require unity editor thing.
		- Can only modify exist costume asset with UABE/UABEA.
	- [x] Live
		- Can only reuse id on each gimmick.
	- [x] DLP
		- This code need improvement.
		- No reward received.
		- Pressing help button will cause softlock.
	- [x] Card
		- Same as costume issue
		- Skill icon is filled but some unused need do.
		- Bond story & Voice navigation will return as default because there is no way to create new one.
		- KO, ZH & JA dictionary skill is not writen, only english right now.
		- Gacha voice is working but background music will stop immediately.
		- Playing on custom live will ended if the active skill is activated (acbmaker code missing).
        - Training tree parameter is missing for each role.
		- Dual skill not supported, A and B condition is doable later.
        - Only JP Client Android working right now.
	- [ ] SBL
		- still not implemented based on fork, do i need make script?
	- [ ] Accessory (not necessary)
	
## How the embedded version work

If you want to learn more about embedded version, checkout the [embedded project](https://github.com/arina999999997/elichika_embedded).

## How the server work

You will just have to read the code if you want more details.
