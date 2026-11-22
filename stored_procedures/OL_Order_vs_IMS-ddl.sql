ALTER PROCEDURE usp_RptOLOrderVsIMS
	@user_id				AS VARCHAR(20)	= '',
	@region					AS VARCHAR(35), 
	@zone					AS VARCHAR(35),
	@TTYCode				AS VARCHAR(5) = '',
	@BaseCode				AS VARCHAR(10) = '',
	@DistributorCode		AS VARCHAR(10) = '',
	@SRCode					AS VARCHAR(6) = '',
	@BeatCode				AS VARCHAR(6) = '',	
	@FDate					AS VARCHAR(35) = '',
	@TDate					AS VARCHAR(35) = '',
	@Start					AS INT = 0,
	@Limit					AS INT = 0,
	@BrandCode				AS VARCHAR(4000) = '',
	@Export					AS SMALLINT = 0
AS
--*/
SET NOCOUNT ON
SET ANSI_NULLS ON
SET ANSI_WARNINGS ON
/*
--exec usp_RptOLOrderVsIMS 'admin', 'North', 'Dhaka North', 'ATK01', 'K00224', '', '', '', '2025-12-01', '2025-12-14', 0, 0, ''
DECLARE
	@user_id				AS VARCHAR(20),
	@region					AS VARCHAR(35), 
	@zone					AS VARCHAR(35),
	@TTYCode				AS VARCHAR(5),
	@BaseCode				AS VARCHAR(10) = '',
	@DistributorCode		AS VARCHAR(10),
	@BeatCode				AS VARCHAR(6),
	@SRCode					AS VARCHAR(6),
	@FDate					AS VARCHAR(35),
	@TDate					AS VARCHAR(35),
	@Start					AS INT = 0,
	@Limit					AS INT = 0, 
	@BrandCode				AS VARCHAR(4000),
	@Export					AS SMALLINT = 0

SET @user_id				= ''
SET	@region					= '' 
SET	@zone					= ''
SET @TTYCode				= ''
SET @BaseCode				= ''
SET @DistributorCode		= ''
SET @BeatCode				= ''
SET @SRCode					= ''
SET @FDate					= '2026-10-01'
SET	@TDate					= '2026-10-07'
SET @Start					= 0
SET	@Limit					= 0
SET @BrandCode				= ''
--*/

CREATE TABLE #basic
(
	[region] [VARCHAR] (35),
	[zone] [VARCHAR] (35),
	[ttycode] [VARCHAR] (5)
)

CREATE TABLE #territory
(
	[Code] [VARCHAR] (10),
	[territoryname] [VARCHAR] (50)
)

CREATE TABLE #dist
(
	[DistributorCode] [VARCHAR] (10)
)

CREATE TABLE #Brands
(
	[Code] [varchar] (4)
)

CREATE TABLE #Pros
(
	[Code] [varchar] (10)
)

/*---------Basic -----------*/
INSERT INTO #basic
SELECT * 
FROM v_SRBasic
WHERE (@region = '' OR region = @region)
	AND (@zone = '' OR zone = @zone)
	AND (@ttycode = '' OR ttycode = @ttycode)
/*--------------------------*/

IF @BrandCode <> '' 
  BEGIN
    INSERT INTO #Brands(Code) 
	SELECT * FROM STRING_SPLIT(@BrandCode, ',')    
  END

IF (@BrandCode = '')
	BEGIN
		INSERT INTO #Brands
		SELECT BrandCode
		FROM ProdBrand
	END
/*---------Territory-----------*/
IF ((SELECT COUNT(territory_code) 
	FROM user_territory
	WHERE user_id = @user_id) > 0)
	BEGIN
		INSERT INTO #territory
		SELECT territory_code, t.TerritoryName
		FROM user_territory ut
			INNER JOIN #basic b
				ON ut.territory_code = b.ttycode
			INNER JOIN Territory t
				ON ut.territory_code = t.TerritoryCode
		WHERE user_id = @user_id
	END
ELSE
	BEGIN
		INSERT INTO #territory
		SELECT TerritoryCode, t.TerritoryName	
		FROM Territory t
			INNER JOIN #basic b
				ON t.territorycode = b.ttycode
	END


IF ((SELECT COUNT(distributor_code) 
	FROM user_distributor
	WHERE user_id = @user_id) > 0)
	BEGIN
		INSERT INTO #dist
		SELECT distributor_code
		FROM user_distributor
		WHERE user_id = @user_id
	END
ELSE
	BEGIN
		INSERT INTO #dist
		SELECT d.distributorcode
		FROM Distributor d
			INNER JOIN #territory t
				ON d.TerritoryCode = t.Code
			INNER JOIN v_DBBase db
				ON d.DistributorCode = db.DistributorCode
		WHERE (@basecode = '' OR db.basecode = @BaseCode)
	END

CREATE TABLE #location
(
	[distributorcode]	[varchar] (10),
	[locationcode]	[varchar] (10),
	[locationname]	[varchar] (100)
)
INSERT INTO #location
SELECT DISTINCT d.DistributorCode, b.basecode, b.basename
FROM v_DBBase b
	INNER JOIN #dist d
		ON b.DistributorCode = d.DistributorCode

IF @FDate = '' SET @FDate = CAST(CAST(YEAR(GETDATE()) AS VARCHAR(4))+ '-'+
							CAST(MONTH(GETDATE()) AS VARCHAR(2))+'-01' AS DATETIME)

IF @TDate = '' SET @TDate = CAST(LEFT(GETDATE(), 11) AS DATETIME)

CREATE TABLE #ovd (
	[InvoiceID] 		[NUMERIC] (18, 0),
	[InvoiceNo] 		[VARCHAR] (15),
	[invyear] 			[VARCHAR] (4)  DEFAULT(''),
	[invmonth] 			[VARCHAR] (3)  DEFAULT(''),
	[invday] 			[VARCHAR] (2)   DEFAULT(''),
	[areacode] 			[VARCHAR] (5),
	[area] 				[VARCHAR] (40),
	[orderdate] 		[VARCHAR] (35) NULL,
	[distributorcode] 	[VARCHAR] (3),
	[sdmscode] 			[VARCHAR] (100),
	[distributorname] 	[VARCHAR] (50),
	[territorycode] 	[VARCHAR] (5),
	[territory] 		[VARCHAR] (40),
	[srcode] 			[VARCHAR] (6),
	[srname] 			[VARCHAR] (50),
	[beatcode] 			[VARCHAR] (6),
	[beatname] 			[VARCHAR] (50),
	[upazilla] 			[VARCHAR] (65),
	[customercode] 		[VARCHAR] (8),
	[customername] 		[VARCHAR] (50),
	[channelname] 		[VARCHAR] (50),
	[brand] 			[VARCHAR] (47),
	[productcode] 		[VARCHAR] (10),
	[product] 			[VARCHAR] (65),
	[tp] 				[NUMERIC] (18, 2) DEFAULT(0),
	[orderinpcs] 		[NUMERIC] (18, 2) DEFAULT(0),
	[deliveryinpcs] 		[NUMERIC] (18, 2) DEFAULT(0),
	[orderamount] 		[NUMERIC] (18, 2) DEFAULT(0),
	[deliveryamount] 		[NUMERIC] (18, 2) DEFAULT(0),
	[bonus] 			[NUMERIC] (18, 0) DEFAULT(0),
	[imsbonus] 			[NUMERIC] (18, 0) DEFAULT(0),
	[InvoiceDiscount] 		[VARCHAR] (15) DEFAULT(''),
	[invdiscountvalue] 		[NUMERIC] (18, 2)  DEFAULT(0),
	[imsinvdiscountvalue] 		[NUMERIC] (18, 2) NULL DEFAULT(0),
	[productdiscount] 		[NUMERIC] (18, 2)  DEFAULT(0),
	[imsproductdiscount] 		[NUMERIC] (18, 2) DEFAULT(0),
	[undeliveredamount] 		[NUMERIC] (18, 2) DEFAULT(0),
	[bouncedamount] 		[NUMERIC] (18, 2)  DEFAULT(0),
	[Delivered] 		[SMALLINT],
	[Latitude]					[NUMERIC] (18, 8) DEFAULT(0),
	[Longitude]					[NUMERIC] (18, 8) DEFAULT(0),
	[cLatitude]					[NUMERIC] (18, 8) DEFAULT(0),
	[cLongitude]				[NUMERIC] (18, 8) DEFAULT(0),
	[distance]					[NUMERIC] (18, 2) DEFAULT(0),
	[CreditCode]				[VARCHAR] (10) DEFAULT(''),
	[srtype]					[VARCHAR] (65) DEFAULT('')
)

INSERT INTO #ovd([InvoiceID], [InvoiceNo], [invyear], [invmonth], [invday], [areacode], [orderdate], [distributorcode], [sdmscode],
	[distributorname], [territorycode], [srcode], [beatcode], [customercode], [productcode], [tp], [orderinpcs],
	[orderamount], [bonus], [InvoiceDiscount], [invdiscountvalue], [productdiscount], [undeliveredamount], [Delivered],
	[Latitude], [Longitude])
SELECT oim.InvoiceID, oim.InvoiceNo, YEAR(oim.orderdate) AS invyear, LEFT(DATENAME(MONTH, oim.OrderDate), 3) AS invmonth, DAY(oim.OrderDate) AS invday,
	d.TerritoryCode AS areacode, CONVERT(VARCHAR(35), oim.orderdate, 107) AS orderdate,
	oim.distributorcode, ISNULL(dm.HygieneCode, d.CustomerCodePrimary) AS sdmscode, d.distributorname, d.territorycode, oim.srcode, 
	oim.beatcode, oim.customercode, oid.productcode, SUM(oid.UnitPrice+oid.UnitVat) AS tp, SUM(oid.SalesQty) AS orderinpcs,	
	CAST(SUM((oid.SalesQTY * (oid.UnitPrice+oid.UnitVAT))-(oid.Discount+oid.ManDiscount)) AS NUMERIC(18, 2)) AS orderamount,
	SUM(oid.BonusQty) AS bonus, oim.InvoiceDiscount, SUM(oid.mandiscount) AS invdiscountvalue, 
	SUM(oid.discount) AS productdiscount,
	(CASE WHEN oim.Delivered = 0 
		THEN CAST(SUM((oid.SalesQTY * (oid.UnitPrice+oid.UnitVAT))-(oid.Discount+oid.ManDiscount)) AS NUMERIC(18, 2))
		ELSE 0
	END) AS undeliveredamount, oim.Delivered, oim.Latitude, oim.Longitude
FROM OrderInvoiceMaster oim
	INNER JOIN OrderInvoiceDetails oid
		ON oim.InvoiceID = oid.InvoiceID
	INNER JOIN Distributor d
		ON oim.DistributorCode = d.DistributorCode
	INNER JOIN #dist ud
		ON oim.DistributorCode = ud.DistributorCode
	LEFT JOIN DistributorHygieneMapping dm
		ON d.CustomerCodePrimary = dm.DistributorCode
	INNER JOIN Product p
		ON oid.ProductCode = p.ProductCode
	INNER JOIN #Brands br
		ON p.BrandCode = br.Code
WHERE (oim.isDeleted = 0 AND oid.isDeleted = 0)
	AND (@TTYCode = '' OR d.TerritoryCode = @TTYCode)
	AND (@DistributorCode = '' OR (oim.DistributorCode = @DistributorCode OR d.CustomerCodePrimary = @DistributorCode))
	AND (@SRCode = '' OR oim.SRCode = @SRCode)
	AND (@BeatCode = '' OR oim.BeatCode = @BeatCode)
	AND oim.OrderDate BETWEEN @FDate AND @TDate
	--AND (@BrandCode = '' OR p.BrandCode = @BrandCode)	
GROUP BY oim.InvoiceID, oim.InvoiceNo, oim.orderdate, oim.DistributorCode, 
	ISNULL(dm.HygieneCode, d.CustomerCodePrimary), d.distributorname,
	d.TerritoryCode, oim.SRCode, oim.beatcode, 
	oim.customercode, oid.productcode,oim.InvoiceDiscount,
	oim.Delivered, oim.Latitude, oim.Longitude, dm.CreditCode

/*
INSERT INTO #ovd
SELECT oim.InvoiceID, oim.InvoiceNo, YEAR(oim.orderdate) AS invyear, LEFT(DATENAME(MONTH, oim.OrderDate), 3) AS invmonth, DAY(oim.OrderDate) AS invday,
	d.TerritoryCode AS areacode, t.TerritoryName AS area, CONVERT(VARCHAR(35), oim.orderdate, 107) AS orderdate,
	oim.distributorcode, ISNULL(dm.HygieneCode, d.CustomerCodePrimary) AS sdmscode, d.distributorname, d.territorycode, t.TerritoryName AS territory, oim.srcode, sr.srname,
	oim.beatcode, b.beatname, b.upazilla, oim.customercode, c.customername, ISNULL(ct.ChannelDesc, '') AS channelname, pb.brandcode + ' - ' + pb.brandname AS brand,
	oid.productcode, oid.productcode + ' - ' + p.productname AS product, SUM(oid.UnitPrice+oid.UnitVat) AS tp, SUM(oid.SalesQty) AS orderinpcs,	
	CAST(0 AS NUMERIC(18, 0)) AS deliveryinpcs, CAST(SUM((oid.SalesQTY * (oid.UnitPrice+oid.UnitVAT))-(oid.Discount+oid.ManDiscount)) AS NUMERIC(18, 2)) AS orderamount,
	CAST(0 AS NUMERIC(18, 2)) AS deliveryamount, SUM(oid.BonusQty) AS bonus, 0 AS imsbonus, oim.InvoiceDiscount, SUM(oid.mandiscount) AS invdiscountvalue, 0 AS imsinvdiscount,
	SUM(oid.discount) AS productdiscount, CAST(0 AS NUMERIC(18, 2)) AS imsproductdiscount,
	(CASE WHEN oim.Delivered = 0 
		THEN CAST(SUM((oid.SalesQTY * (oid.UnitPrice+oid.UnitVAT))-(oid.Discount+oid.ManDiscount)) AS NUMERIC(18, 2))
		ELSE 0
	END) AS undeliveredamount, CAST(0 AS NUMERIC(18, 2)) AS bouncedamount,  oim.Delivered, oim.Latitude, oim.Longitude,
	cl.Latitude AS customerlat, cl.Longitude AS customerlon,
	(CASE WHEN cl.Latitude IS NULL
		THEN NULL
		ELSE
			(CASE WHEN ISNULL(FLOOR(GEOGRAPHY::Point(cl.latitude, cl.longitude, 4326).STDistance(GEOGRAPHY::Point(oim.latitude, oim.longitude, 4326))), 0) = 0
				THEN 1
				ELSE ISNULL(FLOOR(GEOGRAPHY::Point(cl.latitude, cl.longitude, 4326).STDistance(GEOGRAPHY::Point(oim.latitude, oim.longitude, 4326))), 0)
			END)
	END) AS distance, dm.CreditCode, st.TypeDetails AS srtype
FROM OrderInvoiceMaster oim
	INNER JOIN OrderInvoiceDetails oid
		ON oim.InvoiceID = oid.InvoiceID
	INNER JOIN sr
		ON oim.SRCode = sr.SRCode
	INNER JOIN Beat b
		ON oim.BeatCode = b.BeatCode
	INNER JOIN Customer c
		ON oim.CustomerCode = c.CustomerCode
	INNER JOIN Product p
		ON oid.ProductCode = p.ProductCode
	INNER JOIN ProdBrand pb
		ON p.BrandCode = pb.BrandCode
	LEFT JOIN ProdCategory pc
		ON P.ProductCategory = PC.CategoryCode
	INNER JOIN Distributor d
		ON oim.DistributorCode = d.DistributorCode
	INNER JOIN Territory t
		ON d.TerritoryCode = t.TerritoryCode
	INNER JOIN #dist ud
		ON oim.DistributorCode = ud.DistributorCode
	LEFT JOIN ChannelType ct
		ON c.ChannelType = ct.ChannelType
	LEFT JOIN DistributorHygieneMapping dm
		ON d.CustomerCodePrimary = dm.DistributorCode
	LEFT JOIN CustomerLocation cl
		ON c.CustomerCode = cl.CustomerCode
	INNER JOIN SRType st
		ON sr.SRTypeCode = st.SRTypeCode
	INNER JOIN #Brands br
		ON p.BrandCode = br.Code
WHERE (oim.isDeleted = 0 AND oid.isDeleted = 0)
	AND (@TTYCode = '' OR d.TerritoryCode = @TTYCode)
	AND (@DistributorCode = '' OR (oim.DistributorCode = @DistributorCode OR d.CustomerCodePrimary = @DistributorCode))
	AND (@SRCode = '' OR oim.SRCode = @SRCode)
	AND (@BeatCode = '' OR oim.BeatCode = @BeatCode)
	AND oim.OrderDate BETWEEN @FDate AND @TDate
	--AND (@BrandCode = '' OR p.BrandCode = @BrandCode)	
GROUP BY oim.InvoiceID, oim.InvoiceNo, oim.orderdate, oim.DistributorCode, 
	ISNULL(dm.HygieneCode, d.CustomerCodePrimary), d.distributorname,
	d.TerritoryCode, t.TerritoryName, oim.SRCode, sr.SRName, oim.beatcode, b.beatname, b.upazilla, 
	oim.customercode, c.customername, ISNULL(ct.channeldesc, ''), pb.brandcode, pb.brandname,
	oid.productcode, p.productname, oim.InvoiceDiscount,
	oim.Delivered, oim.Latitude, oim.Longitude, cl.Latitude, cl.Longitude, dm.CreditCode, st.TypeDetails
--*/


INSERT INTO #ovd([InvoiceID], [InvoiceNo], [invyear], [invmonth], [invday], [areacode], [orderdate], [distributorcode], [sdmscode],
	[distributorname], [territorycode], [srcode], [beatcode], [customercode], [productcode], [tp], [deliveryinpcs],
	[deliveryamount], [imsbonus], [InvoiceDiscount], [invdiscountvalue], [imsproductdiscount], [delivered],
	[Latitude], [Longitude])
SELECT oim.InvoiceID, oim.InvoiceNo, YEAR(oim.orderdate) AS invyear, LEFT(DATENAME(MONTH, oim.OrderDate), 3) AS invmonth, DAY(oim.OrderDate) AS invday,
	d.TerritoryCode AS areacode, CONVERT(VARCHAR(35), oim.orderdate, 107) AS orderdate,
	oim.distributorcode, ISNULL(dm.HygieneCode, d.CustomerCodePrimary) AS sdmscode, d.distributorname, d.territorycode, oim.srcode, 
	oim.beatcode, oim.customercode, oid.productcode, SUM(oid.UnitPrice+oid.UnitVat) AS tp, SUM(oid.DeliveryQTY) AS deliveryinpcs,	
	CAST(SUM((oid.DeliveryQTY * (oid.UnitPrice+oid.UnitVAT))-(oid.Discount+oid.ManDiscount)) AS NUMERIC(18, 2)) AS deliveryamount,
	SUM(oid.DeliveryBonusQTY) AS imsbonus, oim.InvoiceDiscount, SUM(oid.mandiscount) AS invdiscountvalue, 
	SUM(oid.discount) AS imsproductdiscount, 1 AS Delivered, oim.Latitude, oim.Longitude
FROM DeliveryInvoiceMaster oim
	INNER JOIN DeliveryInvoiceDetails oid
		ON oim.InvoiceID = oid.InvoiceID
	INNER JOIN Distributor d
		ON oim.DistributorCode = d.DistributorCode
	INNER JOIN #dist ud
		ON oim.DistributorCode = ud.DistributorCode
	LEFT JOIN DistributorHygieneMapping dm
		ON d.CustomerCodePrimary = dm.DistributorCode
	INNER JOIN Product p
		ON oid.ProductCode = p.ProductCode
	INNER JOIN #Brands br
		ON p.BrandCode = br.Code
WHERE (@TTYCode = '' OR d.TerritoryCode = @TTYCode)
	AND (@DistributorCode = '' OR (oim.DistributorCode = @DistributorCode OR d.CustomerCodePrimary = @DistributorCode))
	AND (@SRCode = '' OR oim.SRCode = @SRCode)
	AND (@BeatCode = '' OR oim.BeatCode = @BeatCode)
	AND oim.OrderDate BETWEEN @FDate AND @TDate
	--AND (@BrandCode = '' OR p.BrandCode = @BrandCode)	
GROUP BY oim.InvoiceID, oim.InvoiceNo, oim.orderdate, oim.DistributorCode, 
	ISNULL(dm.HygieneCode, d.CustomerCodePrimary), d.distributorname,
	d.TerritoryCode, oim.SRCode, oim.beatcode, 
	oim.customercode, oid.productcode,oim.InvoiceDiscount,
	oim.Latitude, oim.Longitude, dm.CreditCode
/*
INSERT INTO #ovd
SELECT oim.InvoiceID, oim.InvoiceNo, YEAR(oim.orderdate) AS invyear, LEFT(DATENAME(MONTH, oim.OrderDate), 3) AS invmonth, DAY(oim.OrderDate) AS invday,
	d.TerritoryCode AS areacode, t.TerritoryName AS area, CONVERT(VARCHAR(35), oim.orderdate, 107) AS orderdate,
	oim.distributorcode, ISNULL(dm.HygieneCode, d.CustomerCodePrimary) AS sdmscode, d.distributorname, d.territorycode, t.TerritoryName AS territory, oim.srcode, sr.srname,
	oim.beatcode, b.beatname, b.upazilla, oim.customercode, c.customername, ISNULL(ct.ChannelDesc, '') AS channelname, pb.brandcode + ' - ' + pb.brandname AS brand,
	oid.productcode, oid.productcode + ' - ' + p.productname AS product, SUM(oid.UnitPrice+oid.UnitVat) AS tp, 0 AS orderinpcs,	
	SUM(oid.DeliveryQTY) AS deliveryinpcs, 0 AS orderamount,
	CAST(SUM((oid.DeliveryQTY * (oid.UnitPrice+oid.UnitVAT))-(oid.Discount+oid.ManDiscount)) AS NUMERIC(18, 2)) AS deliveryamount, 0 AS bounce,  
	SUM(oid.DeliveryBonusQty) AS imsbonus, oim.InvoiceDiscount, 0, SUM(oid.mandiscount) AS imsinvdiscountvalue,
	0 AS productdiscount, SUM(oid.discount) AS imsproductdiscount,
	0 AS undeliveredamount, CAST(0 AS NUMERIC(18, 2)) AS bouncedamount,  1, oim.Latitude, oim.Longitude,
	cl.Latitude AS customerlat, cl.Longitude AS customerlon,
	(CASE WHEN cl.Latitude IS NULL
		THEN NULL
		ELSE
			(CASE WHEN ISNULL(FLOOR(GEOGRAPHY::Point(cl.latitude, cl.longitude, 4326).STDistance(GEOGRAPHY::Point(oim.latitude, oim.longitude, 4326))), 0) = 0
				THEN 1
				ELSE ISNULL(FLOOR(GEOGRAPHY::Point(cl.latitude, cl.longitude, 4326).STDistance(GEOGRAPHY::Point(oim.latitude, oim.longitude, 4326))), 0)
			END)
	END) AS distance, dm.CreditCode, st.TypeDetails AS srtype
FROM DeliveryInvoiceMaster oim
	INNER JOIN DeliveryInvoiceDetails oid
		ON oim.InvoiceID = oid.InvoiceID
	INNER JOIN sr
		ON oim.SRCode = sr.SRCode
	INNER JOIN Beat b
		ON oim.BeatCode = b.BeatCode
	INNER JOIN Customer c
		ON oim.CustomerCode = c.CustomerCode
	INNER JOIN Product p
		ON oid.ProductCode = p.ProductCode
	INNER JOIN ProdBrand pb
		ON p.BrandCode = pb.BrandCode
	LEFT JOIN ProdCategory pc
		ON P.ProductCategory = PC.CategoryCode
	INNER JOIN Distributor d
		ON oim.DistributorCode = d.DistributorCode
	INNER JOIN Territory t
		ON d.TerritoryCode = t.TerritoryCode
	INNER JOIN #dist ud
		ON oim.DistributorCode = ud.DistributorCode
	LEFT JOIN ChannelType ct
		ON c.ChannelType = ct.ChannelType
	LEFT JOIN DistributorHygieneMapping dm
		ON d.CustomerCodePrimary = dm.DistributorCode
	LEFT JOIN CustomerLocation cl
		ON c.CustomerCode = cl.CustomerCode
	INNER JOIN SRType st
		ON sr.SRTypeCode = st.SRTypeCode
	INNER JOIN #Brands br
		ON p.BrandCode = br.Code
WHERE (@TTYCode = '' OR d.TerritoryCode = @TTYCode)
	AND (@DistributorCode = '' OR (oim.DistributorCode = @DistributorCode OR d.CustomerCodePrimary = @DistributorCode))
	AND (@SRCode = '' OR oim.SRCode = @SRCode)
	AND (@BeatCode = '' OR oim.BeatCode = @BeatCode)
	AND oim.OrderDate BETWEEN @FDate AND @TDate
	--AND (@BrandCode = '' OR p.BrandCode = @BrandCode)	
GROUP BY oim.InvoiceID, oim.InvoiceNo, oim.orderdate, oim.DistributorCode, 
	ISNULL(dm.HygieneCode, d.CustomerCodePrimary), d.distributorname,
	d.TerritoryCode, t.TerritoryName, oim.SRCode, sr.SRName, oim.beatcode, b.beatname, b.upazilla, 
	oim.customercode, c.customername, ISNULL(ct.channeldesc, ''), pb.brandcode, pb.brandname,
	oid.productcode, p.productname, oim.InvoiceDiscount, oim.Latitude, oim.Longitude, cl.Latitude, 
	cl.Longitude, dm.CreditCode, st.TypeDetails
--*/
/*
UPDATE #ovd
	SET deliveryinpcs = oid.deliveryqty,
		deliveryamount = oid.deliveryamount, 
		imsbonus = oid.bonus, 
		invdiscountvalue = oid.mandiscount,
		productdiscount = oid.productdiscount, 
		imsproductdiscount = oid.imsproductdiscount,	
		bouncedamount = (ovd.orderamount - oid.deliveryamount)
FROM #ovd ovd
	INNER JOIN (
		SELECT InvoiceID, ProductCode, 
			SUM(oid.DeliveryQty) AS deliveryqty,
			(CASE WHEN SUM(oid.DeliveryQty) = 0 
				THEN 0 
				ELSE CAST(SUM((oid.deliveryqty * (oid.unitprice+oid.unitvat))-(oid.discount+oid.mandiscount)) AS NUMERIC(18, 2)) 
			END) AS deliveryamount, SUM(oid.DeliveryBonusQty) AS bonus, SUM(oid.mandiscount) AS mandiscount,
			SUM(oid.discount) AS productdiscount, SUM(oid.Discount) AS imsproductdiscount
		FROM DeliveryInvoiceDetails oid
		WHERE InvoiceID IN (SELECT DISTINCT InvoiceID FROM #ovd)
		GROUP BY InvoiceID, ProductCode
	) oid ON ovd.InvoiceID = oid.InvoiceID
		AND ovd.ProductCode = oid.ProductCode
*/	
UPDATE #ovd
	SET InvoiceDiscount = ''
WHERE deliveryamount = 0

UPDATE #ovd
	SET territory = t.TerritoryName,
		area = t.territoryname
FROM #ovd o
	INNER JOIN #territory t
		ON o.TerritoryCode = t.Code

UPDATE #ovd
	SET beatname = b.beatname, upazilla = b.Upazilla
FROM #ovd o
	INNER JOIN Beat b
		ON o.beatcode = b.BeatCode

UPDATE #ovd
	SET srname = s.srname, srtype = s.srtype
FROM #ovd o
	INNER JOIN (
		SELECT srcode, srname, ISNULL(typedetails, '') AS srtype
		FROM SR 
			LEFT JOIN SRType st
				ON sr.SRTypeCode = st.SRTypeCode
	) s ON o.srcode = s.SRCode

UPDATE #ovd
	SET CreditCode = ISNULL(dm.CreditCode, '')
FROM #ovd o
	INNER JOIN Distributor d
		ON o.distributorcode = d.DistributorCode
	LEFT JOIN DistributorHygieneMapping dm
		ON d.CustomerCodePrimary = dm.DistributorCode

UPDATE #ovd
	SET customername = c.customername, channelname = ISNULL(ct.ChannelDesc, ''),
	cLatitude = cl.Latitude, cLongitude = cl.Longitude
FROM #ovd o
	INNER JOIN Customer c
		ON o.customercode = c.CustomerCode
	LEFT JOIN ChannelType ct
		ON c.ChannelType = ct.ChannelType
	LEFT JOIN CustomerLocation cl
		ON c.CustomerCode = cl.CustomerCode

UPDATE #ovd 
	SET product = p.productcode + ' - ' + p.productname, brand = pb.brandcode + ' - ' + pb.brandname
FROM #ovd o
	INNER JOIN Product p
		ON o.productcode = p.ProductCode
	INNER JOIN ProdBrand pb
		ON p.BrandCode = pb.BrandCode

UPDATE #ovd
	SET distance = (CASE WHEN d.cLatitude IS NULL
			THEN NULL
			ELSE
				(CASE WHEN ISNULL(FLOOR(GEOGRAPHY::Point(d.clatitude, d.clongitude, 4326).STDistance(GEOGRAPHY::Point(d.latitude, d.longitude, 4326))), 0) = 0
					THEN 1
					ELSE ISNULL(FLOOR(GEOGRAPHY::Point(d.clatitude, d.clongitude, 4326).STDistance(GEOGRAPHY::Point(d.latitude, d.longitude, 4326))), 0)
				END)
		END) 
FROM #ovd o
	INNER JOIN (
		SELECT DISTINCT customercode, latitude, longitude, clatitude, clongitude
		FROM #ovd		
	) d ON o.customercode = d.customercode

IF @Export = 0
	BEGIN
		SELECT division, zone, locationcode, locationname, areacode, area, invoiceno, invyear, invmonth, invday, distributorcode, sdmscode, distributorname, 
				territorycode, territory, srcode, srname, srtype, beatcode, beatname, upazilla, customercode, customername, channelname, 
				brand, product, tp, orderinpcs, deliveryinpcs, orderamount, deliveryamount, bonus, imsbonus, invoicediscount, 
				invdiscountvalue, imsinvdiscountvalue, productdiscount, imsproductdiscount, undeliveredamount, bouncedamount, [status], 
				latitude, longitude, cLatitude, clongitude, distance, beattype, creditcode
		FROM (
			SELECT ISNULL(sb.region, '') AS division, ISNULL(sb.zone, '') AS zone, ISNULL(l.locationcode, '') AS locationcode, ISNULL(l.locationname, '')  AS locationname,
				areacode, area, invoiceno, invyear, invmonth, invday, o.distributorcode, sdmscode, o.distributorname, 
				territorycode, territory, srcode, srname, srtype, o.beatcode, o.beatname, o.upazilla, customercode, customername, channelname, brand, 
				product, tp, SUM(orderinpcs) AS orderinpcs, SUM(deliveryinpcs) AS deliveryinpcs,
				SUM(orderamount) AS orderamount, SUM(deliveryamount) AS deliveryamount, SUM(bonus) AS bonus, SUM(imsbonus) AS imsbonus,
				ISNULL((SELECT SUM(orderamount) FROM #ovd WHERE Delivered = 0 AND invoiceno = o.invoiceno AND product = o.product), 0) AS undeliveredamount, 
				CAST(((CASE WHEN delivered = 1 
							THEN (CASE WHEN SUM(orderamount) - SUM(deliveryamount) > 0 THEN SUM(orderamount) - SUM(deliveryamount) ELSE 0 END)
							ELSE 0
						END)) AS VARCHAR(15)) AS bouncedamount, 
				SUM(invdiscountvalue) AS invdiscountvalue,
				SUM(imsinvdiscountvalue) AS imsinvdiscountvalue, SUM(productdiscount) AS productdiscount, SUM(imsproductdiscount) AS imsproductdiscount,
				(CASE WHEN delivered = 0 THEN 'Undelivered' ELSE 'Delivered' END) AS [status], invoicediscount,
				ROW_NUMBER() OVER (ORDER BY zone, o.DistributorCode, area, SRCode, o.BeatCode, 
					CustomerCode, product) AS row, latitude, longitude, cLatitude, clongitude, distance, b.beattype,
				(CASE WHEN CreditCode = '' THEN sdmscode ELSE CreditCode END) AS creditcode
			FROM #ovd o
				LEFT JOIN v_srbasic sb
						ON territorycode = sb.ttycode
				LEFT JOIN Beat b
					ON o.BeatCode = b.BeatCode
				LEFT JOIN #location l
					ON o.distributorcode = l.distributorcode
			GROUP BY sb.region, sb.zone, l.locationcode, l.locationname, invoiceno, invyear, invmonth, invday, 	areacode, area, o.DistributorCode, sdmscode, distributorname, 
				territorycode, territory, SRCode, srname, o.BeatCode, o.BeatName, o.upazilla,CustomerCode, customername, channelname, brand, 
				product, tp, invoicediscount, delivered, latitude, longitude, clongitude, cLatitude, distance, b.beattype, o.CreditCode, srtype
		) ovd
		WHERE (@Limit = 0 OR (ovd.row > @Start and ovd.row <= @Limit))
		ORDER BY ovd.division, ovd.zone, ovd.DistributorCode, ovd.area, ovd.SRCode, ovd.BeatCode, 
			ovd.CustomerCode, ovd.invoiceno, ovd.product	

		SELECT '8' AS [Division], '8' AS [Zone], '6' AS [Location Code], '6' AS [Location], '8' AS [Area Code], '12' AS [Area], '8' AS [Invoice No], '8' AS [Year],
			'8' AS [Month], '8' AS [Day], '10' AS [DB Code], '10' AS [SDMS Code],
			'24' AS [DB Name], '8' AS [DB Location Code], '16' AS [DB Location], '8' AS [SR Code],
			'24' AS [SR Name], '10' AS [SR Type], '8' AS [Beat Code], '20' AS [Beat Name], '20' AS [Upazilla],
			'12' AS [Outlet Code], '28' AS [Outlet Name], '10' AS [Channel], '15' AS [Order Brand],
			'35' AS [Order SKU], '8' AS [TP], '12' AS [Order in Pcs], '12' AS [IMS in Pcs],
			'14' AS [Total Order], '14' AS [Total IMS],	'8' AS [Bonus], '8' AS [IMS Bonus], '14' AS [Invoice Discount], 
			'14' AS [Inv. Discount Value], '14' AS [IMS Inv. Discount Value], '14' AS [Order Product Discount], '14' AS [IMS Product Discount], 
			'14' AS [Undelivered Order Value], '14' AS [Bounced Order Value], '14' AS [Delivery Status],
			'14' AS Latitude, '14' AS Longitude, '14' AS [Customer Latitude], '14' AS [Customer Longitude], 
			'10' AS [Distance (In Meters)], '14' AS [Beat Type], '10' AS [Extend Code]
	END
ELSE
	BEGIN		
		SELECT [Division], [Zone], [Location Code], [Location], [Area Code], [Area], [Invoice No], [Year], [Month], [Day], [DB Code], 
			[SDMS Code], [DB Name], [DB Location Code], [DB Location], [SR Code], [SR Name], [SR Type], [Beat Code], [Beat Name], 
			[Upazilla], [Outlet Code], [Outlet Name], [Channel], 
			[Order Brand], [Order SKU], [TP], [Order in Pcs], [IMS in Pcs], [Total Order], [Total IMS], [Bonus], [IMS Bonus], [Invoice Discount], 
			[Inv. Discount Value], [IMS Inv. Discount Value], [Order Product Discount], [IMS Product Discount], [Undelivered Order Value], 
			[Bounced Order Value], [Delivery Status], 
			latitude, longitude, [Customer Latitude], [Customer Longitude], [Distance (In Meters)], [Beat Type], [Extend Code]
		FROM (
			SELECT CAST('Division' AS VARCHAR(65)) AS [Division], 'Zone' AS [Zone], 'Location Code' AS [Location Code], 'Location' AS [Location], 
			'Area Code' AS [Area Code], 'Area' AS [Area], 'Invoice No' AS [Invoice No], 'Year' AS [Year],
			'Month' AS [Month], 'Day' AS [Day], 'DB Code' AS [DB Code], 'SDMS Code' AS [SDMS Code],
			'DB Name' AS [DB Name], 'DB Location Code' AS [DB Location Code], 'DB Location' AS [DB Location], 'SR Code' AS [SR Code],
			'SR Name' AS [SR Name], 'SR Type' AS [SR Type], 'Beat Code' AS [Beat Code], 'Beat Name' AS [Beat Name], 'Upazilla' AS [Upazilla],
			'Outlet Code' AS [Outlet Code], 'Outlet Name' AS [Outlet Name], 'Channel' AS [Channel], 'Order Brand' AS [Order Brand],
			'Order SKU' AS [Order SKU], 'TP' AS [TP], 'Order in Pcs' AS [Order in Pcs], 'IMS in Pcs' AS [IMS in Pcs],
			'Total Order' AS [Total Order], 'Total IMS' AS [Total IMS],	'Bonus' AS [Bonus], 'IMS Bonus' AS [IMS Bonus], 'Invoice Discount' AS [Invoice Discount], 
			'Inv. Discount Value' AS [Inv. Discount Value], 'IMS Inv. Discount Value' AS [IMS Inv. Discount Value], 
			'Order Product Discount' AS [Order Product Discount], 'IMS Product Discount' AS [IMS Product Discount], 
			'Undelivered Order Value' AS [Undelivered Order Value], 'Bounced Order Value' AS [Bounced Order Value], 'Delivery Status' AS [Delivery Status],
			CAST(0 AS VARCHAR(25)) AS row, 'Latitude' AS Latitude, 'Longitude' AS Longitude, 'Customer Latitude' AS [Customer Latitude], 'Customer Longitude' AS [Customer Longitude], 
			'Distance (In Meters)' AS [Distance (In Meters)], 'Beat Type' AS [Beat Type], 'Extend Code' AS [Extend Code]
			UNION ALL
			SELECT ISNULL(sb.region, '') AS division, ISNULL(sb.zone, '') AS zone, ISNULL(l.locationcode, '') AS locationcode, ISNULL(l.locationname, '')  AS locationname,
				areacode, area, invoiceno, invyear, invmonth, invday, o.distributorcode, sdmscode, dbo.fn_StripChar(o.distributorname) AS distributorname, 
				territorycode, territory, srcode, dbo.fn_StripChar(srname) AS srname, srtype, o.beatcode, dbo.fn_StripChar(o.beatname) AS beatname, 
				dbo.fn_StripChar(o.upazilla) AS upazilla, customercode, dbo.fn_StripChar(customername) AS customername, channelname, brand, 
				product, CAST(tp AS VARCHAR(15)) AS tp, CAST(SUM(orderinpcs) AS VARCHAR(15)) AS orderinpcs, CAST(SUM(deliveryinpcs) AS VARCHAR(15)) AS deliveryinpcs,
				CAST(SUM(orderamount) AS VARCHAR(15)) AS orderamount, CAST(SUM(deliveryamount) AS VARCHAR(15)) AS deliveryamount, CAST(SUM(bonus) AS VARCHAR(15)) AS bonus, 
				CAST(SUM(imsbonus) AS VARCHAR(15)) AS imsbonus, invoicediscount, CAST(SUM(invdiscountvalue) AS VARCHAR(15)) AS invdiscountvalue, 
				CAST(SUM(imsinvdiscountvalue) AS VARCHAR(15)) AS imsinvdiscountvalue, CAST(SUM(productdiscount) AS VARCHAR(15)) AS productdiscount, 
				CAST(SUM(imsproductdiscount) AS VARCHAR(15)) AS imsproductdiscount,
				CAST(ISNULL((SELECT SUM(orderamount) FROM #ovd WHERE Delivered = 0 AND invoiceno = o.invoiceno AND product = o.product), 0) AS VARCHAR(15)) AS undeliveredamount, 
				CAST(((CASE WHEN delivered = 1 
							THEN (CASE WHEN SUM(orderamount) - SUM(deliveryamount) > 0 THEN SUM(orderamount) - SUM(deliveryamount) ELSE 0 END)
							ELSE 0
						END)) AS VARCHAR(15)) AS bouncedamount, 								
				(CASE WHEN delivered = 0 THEN 'Undelivered' ELSE 'Delivered' END) AS [status], 
				CAST(ROW_NUMBER() OVER (ORDER BY zone, o.DistributorCode, area, SRCode, o.BeatCode, 
					CustomerCode, product) AS VARCHAR(25)) AS row, CAST(latitude AS VARCHAR(25)) AS latitude, CAST(longitude AS VARCHAR(25)) AS longitude, 
				CAST(cLatitude AS VARCHAR(25)) AS clatitude, CAST(clongitude AS VARCHAR(25)) as clongitude, CAST(distance AS VARCHAR(25)) AS distance, b.beattype,
				(CASE WHEN CreditCode = '' THEN sdmscode ELSE CreditCode END) AS creditcode
			FROM #ovd o
				LEFT JOIN v_srbasic sb
						ON territorycode = sb.ttycode
				LEFT JOIN Beat b
					ON o.BeatCode = b.BeatCode
				LEFT JOIN #location l
					ON o.distributorcode = l.distributorcode
			GROUP BY sb.region, sb.zone, l.locationcode, l.locationname, invoiceno, invyear, invmonth, invday, 	areacode, area, o.DistributorCode, sdmscode, distributorname, 
				territorycode, territory, SRCode, srname, o.BeatCode, o.BeatName, o.upazilla,CustomerCode, customername, channelname, brand, 
				product, tp, invoicediscount, delivered, latitude, longitude, clongitude, cLatitude, distance, b.beattype, o.CreditCode, srtype
		) ovd
		WHERE (@Limit = 0 OR (ovd.row > @Start and ovd.row <= @Limit))
		ORDER BY (CASE WHEN row = 0 THEN 0 ELSE 1 END), division, zone, [DB Code], area, [SR Code], [Beat Code], 
			[Outlet Code], [Invoice No], [Order SKU]			
	END
--/*
DROP TABLE #ovd
DROP TABLE #Brands
DROP TABLE #dist
DROP TABLE #location
DROP TABLE #Pros
DROP TABLE #territory
DROP TABLE #basic
--*/